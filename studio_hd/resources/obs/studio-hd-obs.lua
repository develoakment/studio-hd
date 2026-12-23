-- Studio-HD – znaczniki i odcinki prosto z OBS-a (GPL-3.0-or-later)
--
-- Dodaj ten plik w OBS: Narzędzia -> Skrypty -> „+”, potem ustaw klawisze w Ustawienia -> Skróty klawiszowe.
-- Plik jest nadpisywany przez Studio-HD przy aktualizacji programu – nie zmieniaj go ręcznie.
--
-- Co robi:
--   * klawisz w trakcie nagrywania zapisuje znacznik w pliku „<nagranie>.studiohd.json” obok filmu,
--   * start nagrywania zakłada folder odcinka z następnym numerem (szablon i folder bazowy ze Studio-HD)
--     i kieruje do niego to jedno nagranie; ustawienia OBS-a zaraz po starcie wracają do poprzednich,
--   * „Nagraj nowy odcinek” (przycisk i klawisz) zaczyna nagrywanie od razu,
--   * „Nagraj w wybranym projekcie…” pokazuje okno Studio-HD z listą projektów i nagrywa do wybranego.
-- Format plików opisuje studio_hd/core/obs_bridge.py.
--
-- Uwaga dla zmian: klawisze działają w wątku skryptów OBS-a, zdarzenia w wątku okna. W obsłudze klawiszy nie wolno
-- wołać obs_frontend_* – czekałyby na okno, a okno mogłoby czekać na skrypt. Wyjątek: recording_active (sam odczyt)
-- i recording_start (z innego wątku tylko wstawia start do kolejki okna).

local obs = obslua

local ffi_ok, ffi = pcall(require, "ffi")       -- uruchamianie okna Studio-HD (OBS nie ma do tego funkcji)

local CONFIG_FILE = "studio-hd-obs.json"
local CHOICE_FILE = "studio-hd-wybor.json"
local EPISODE_FILE = "studiohd-odcinek.json"
local MARKERS_SUFFIX = ".studiohd.json"
local VERSION = 1
local RESTORE_MS = 10000        -- nagrywanie nie ruszyło (błąd) – po tym czasie oddajemy ustawienia OBS-a
local PICK_CANCEL, PICK_EMPTY = 10, 11          -- kody wyjścia okna wyboru (studio_hd/core/obs_targets.py)
local PICK_POLL_MS = 100
local REQUEST_S = 10            -- tyle czeka „Nagraj…”, gdy OBS nie zaczął nagrywać (np. brak miejsca na dysku)
local VIDEO_EXT = { mkv = true, mp4 = true, mov = true, flv = true, ts = true, m4v = true, avi = true, webm = true }

local TEXTS = {
    pl = {
        marker = "Studio-HD: znacznik",
        highlight = "Studio-HD: highlight – początek / koniec",
        chapter = "Studio-HD: rozdział",
        record_new = "Studio-HD: nagraj nowy odcinek",
        record_last = "Studio-HD: nagraj w wybranym projekcie…",
        about = "Znaczniki i odcinki dla Studio-HD. Klawisze ustawisz w: Ustawienia → Skróty klawiszowe (szukaj „Studio-HD”).",
        mode = "Zwykły start nagrywania",
        mode_each = "Nowy odcinek przy każdym nagraniu",
        mode_same = "Kolejne nagrania do tego samego odcinka",
        mode_off = "Nie zakładaj (tylko znaczniki)",
        title = "Tytuł następnego odcinka",
        button_new = "● Nagraj nowy odcinek",
        button_last = "● Nagraj w wybranym projekcie…",
        next = "Nowy odcinek: ",
        picking = "Wybierz projekt w oknie Studio-HD.",
        recording = "Nagrywanie do: ",
        no_config = "Foldery odcinków są wyłączone. Włączysz je w Studio-HD: Ustawienia → OBS.",
        no_base = "Folder bazowy nie istnieje: ",
    },
    en = {
        marker = "Studio-HD: marker",
        highlight = "Studio-HD: highlight – start / end",
        chapter = "Studio-HD: chapter",
        record_new = "Studio-HD: record a new episode",
        record_last = "Studio-HD: record into a chosen project…",
        about = "Markers and episodes for Studio-HD. Set the keys in Settings → Hotkeys (search for “Studio-HD”).",
        mode = "Regular recording start",
        mode_each = "New episode for every recording",
        mode_same = "Keep recording into the same episode",
        mode_off = "Don't create (markers only)",
        title = "Title of the next episode",
        button_new = "● Record a new episode",
        button_last = "● Record into a chosen project…",
        next = "New episode: ",
        picking = "Choose a project in the Studio-HD window.",
        recording = "Recording to: ",
        no_config = "Episode folders are off. Turn them on in Studio-HD: Settings → OBS.",
        no_base = "The base folder does not exist: ",
    },
}

local here = ""                 -- folder skryptu
local lang = "pl"
local settings_ref = nil        -- ustawienia skryptu w OBS (klawisze, tryb, tytuł)
local mode, title = "each", ""
local hotkeys = {}              -- nazwa klawisza -> id skrótu
local saved = nil               -- ustawienia OBS-a podmienione na czas startu nagrywania
local episode = nil             -- odcinek ostatniego nagrania tej sesji: { root, dir, name, project = plik .shd }
local target = nil              -- odcinek trwającego nagrania; nil – nagranie poszło po staremu
local title_used = false        -- tytuł z okna skryptu trafił do nazwy zakładanego odcinka
local request = nil             -- „Nagraj…”: { kind = "new" / "last" / "pick", at, choice } – dotyczy najbliższego startu
local picker = nil              -- uchwyt procesu okna wyboru projektu
local check_picker              -- funkcja czasomierza (definicja niżej)
local rec = nil                 -- trwające nagranie

local function L(key)
    return (TEXTS[lang] or TEXTS.en)[key]
end

local function log(level, text)
    obs.script_log(level, text)
end

-- ---------------------------------------------------------------- pliki i foldery

-- Nazwy w folderze: podfoldery (dirs = true) albo pliki; nil – folderu nie ma.
local function list_dir(path, dirs)
    local d = obs.os_opendir(path)
    if d == nil then
        return nil
    end
    local out = {}
    local e = obs.os_readdir(d)
    while e ~= nil do
        local name = e.d_name
        if name ~= "." and name ~= ".." and (e.directory and true or false) == dirs then
            out[#out + 1] = name
        end
        e = obs.os_readdir(d)
    end
    obs.os_closedir(d)
    return out
end

local function ascii_lower(s)
    return (s:gsub("[A-Z]", function(c) return string.char(c:byte() + 32) end))
end

local function extension(name)
    return ascii_lower(name:match("%.([^%.]+)$") or "")
end

local function safe_name(s)
    s = s:gsub('[<>:"/\\|%?%*%c]+', "_")
    return (s:gsub("^[ .]+", ""):gsub("[ .]+$", ""))
end

local function join(a, b)
    if b == nil or b == "" then
        return a
    end
    return (a:gsub("[/\\]+$", "")) .. "/" .. b
end

-- ---------------------------------------------------------------- ustawienia ze Studio-HD

local function read_config()
    if not obs.os_file_exists(here .. CONFIG_FILE) then
        return nil
    end
    local d = obs.obs_data_create_from_json_file(here .. CONFIG_FILE)
    if d == nil then
        return nil
    end
    local function s(key) return obs.obs_data_get_string(d, key) or "" end
    local c = {
        lang = s("lang"), episodes = obs.obs_data_get_bool(d, "episodes"), base = s("base"), template = s("template"),
        name = s("name"), name_title = s("name_title"), number_pattern = s("number_pattern"),
        digits = obs.obs_data_get_int(d, "digits"), recordings = s("recordings"), folders = {}, roles = {},
    }
    local p = obs.obs_data_get_obj(d, "picker")
    if p ~= nil then
        c.picker = { exe = obs.obs_data_get_string(p, "exe"), args = obs.obs_data_get_string(p, "args"),
                     cwd = obs.obs_data_get_string(p, "cwd") }
        obs.obs_data_release(p)
    end
    local arr = obs.obs_data_get_array(d, "folders")
    if arr ~= nil then
        for i = 0, obs.obs_data_array_count(arr) - 1 do
            local it = obs.obs_data_array_item(arr, i)
            c.folders[#c.folders + 1] = obs.obs_data_get_string(it, "path")
            obs.obs_data_release(it)
        end
        obs.obs_data_array_release(arr)
    end
    local roles = obs.obs_data_get_obj(d, "roles")
    if roles ~= nil then
        for _, r in ipairs({ "recordings", "film", "shorts", "thumbs", "captions", "voice" }) do
            local p = obs.obs_data_get_string(roles, r)
            if p ~= nil and p ~= "" then
                c.roles[r] = p
            end
        end
        obs.obs_data_release(roles)
    end
    obs.obs_data_release(d)
    return c
end

-- ---------------------------------------------------------------- odcinek

local function render_name(cfg, nr)
    local t = safe_name(title)
    local name = (t ~= "") and cfg.name_title or cfg.name
    local values = {
        ["{nr}"] = nr and string.format("%0" .. math.max(1, cfg.digits) .. "d", nr) or "",
        ["{date}"] = os.date("%Y-%m-%d"),
        ["{title}"] = t,
    }
    return safe_name((name:gsub("{%a+}", values)))
end

-- Plik projektu w folderze odcinka; nil – odcinek nie ma jeszcze projektu.
local function project_in(dir)
    for _, f in ipairs(list_dir(dir, false) or {}) do
        if extension(f) == "shd" then
            return join(dir, f)
        end
    end
    return nil
end

-- Folder nagrań odcinka: z jego własnego opisu (szablon mógł się od tego czasu zmienić), a bez opisu – z szablonu.
local function recordings_dir(cfg, dir)
    local sub, file = cfg.recordings, join(dir, EPISODE_FILE)
    local d = obs.os_file_exists(file) and obs.obs_data_create_from_json_file(file) or nil
    if d ~= nil then
        local roles = obs.obs_data_get_obj(d, "roles")
        if roles ~= nil then
            sub = obs.obs_data_get_string(roles, "recordings") or ""
            obs.obs_data_release(roles)
        end
        obs.obs_data_release(d)
    end
    return join(dir, sub)
end

-- Odcinek założony przez skrypt, w którym nic nie nagrano (np. nieudany start) – jego numer używamy ponownie.
local function is_unused(cfg, dir)
    if not obs.os_file_exists(join(dir, EPISODE_FILE)) then
        return false
    end
    if project_in(dir) ~= nil then
        return false
    end
    for _, f in ipairs(list_dir(recordings_dir(cfg, dir), false) or {}) do
        if VIDEO_EXT[extension(f)] then
            return false
        end
    end
    return true
end

-- Ostatni odcinek: folder z największym numerem; wzór bez numeru – ostatnio założony przez skrypt. nil – nie ma.
local function last_episode(cfg, dirs)
    local best, best_name = 0, nil
    local remembered = settings_ref ~= nil and obs.obs_data_get_string(settings_ref, "last") or ""
    for _, n in ipairs(dirs) do
        if cfg.number_pattern == "" then
            if n == remembered then
                return n, nil
            end
        else
            local v = tonumber(ascii_lower(n):match(cfg.number_pattern) or "")
            if v ~= nil and v >= best then
                best, best_name = v, n
            end
        end
    end
    return best_name, best
end

-- Nazwa i numer następnego odcinka: największy istniejący numer + 1 (jak w Studio-HD).
local function next_episode(cfg, dirs)
    if cfg.number_pattern == "" then
        return render_name(cfg, nil), nil
    end
    local best_name, best = last_episode(cfg, dirs)
    if best_name ~= nil and is_unused(cfg, join(cfg.base, best_name)) then
        return best_name, best
    end
    return render_name(cfg, best + 1), best + 1
end

local function write_episode(cfg, dir, nr, name_title)
    local d = obs.obs_data_create()
    obs.obs_data_set_string(d, "format", "studiohd-obs-episode")
    obs.obs_data_set_int(d, "version", VERSION)
    obs.obs_data_set_string(d, "template", cfg.template)
    obs.obs_data_set_int(d, "nr", nr or -1)
    obs.obs_data_set_string(d, "title", name_title)
    obs.obs_data_set_string(d, "date", os.date("%Y-%m-%d"))
    local roles = obs.obs_data_create()
    for r, p in pairs(cfg.roles) do
        obs.obs_data_set_string(roles, r, p)
    end
    obs.obs_data_set_obj(d, "roles", roles)
    obs.obs_data_release(roles)
    local ok = obs.obs_data_save_json(d, join(dir, EPISODE_FILE))
    obs.obs_data_release(d)
    return ok
end

-- Nagrywanie do istniejącego odcinka albo projektu: t = { root, dir, name, nr, project }. Bez projektu i bez opisu
-- dostaje opis – Studio-HD zaproponuje wtedy projekt.
local function open_target(cfg, t)
    if list_dir(t.dir, true) == nil then
        obs.os_mkdirs(t.dir)
    end
    if list_dir(t.dir, true) == nil then
        log(obs.LOG_WARNING, "Studio-HD: cannot write to " .. t.dir)
        return nil
    end
    if t.project == nil and not obs.os_file_exists(join(t.root, EPISODE_FILE)) then
        write_episode(cfg, t.root, t.nr, "")
    end
    episode = t
    log(obs.LOG_INFO, "Studio-HD: " .. (t.project or t.root))
    return t
end

local function take_request()
    local r = request
    request = nil
    if r ~= nil and (obs.obs_get_video_frame_time() - r.at) / 1e9 < REQUEST_S then
        return r.kind, r.choice
    end
    return nil, nil
end

-- Folder na to nagranie: { dir = folder nagrań, name = nazwa pliku } albo nil (nagrywaj po staremu).
local function prepare_episode()
    local kind, choice = take_request()     -- przycisk albo klawisz „Nagraj…” jest ważniejszy niż tryb
    title_used = false
    if mode == "off" and kind == nil then
        return nil
    end
    local cfg = read_config()
    if cfg ~= nil and kind == "pick" then
        return open_target(cfg, choice)
    end
    if cfg == nil or not cfg.episodes or cfg.base == "" then
        return nil
    end
    if kind == nil and mode == "same" and episode ~= nil and list_dir(episode.dir, true) ~= nil then
        episode.project = episode.project or project_in(episode.root)        -- projekt mógł powstać po nagraniu
        return episode
    end
    local dirs = list_dir(cfg.base, true)
    if dirs == nil then
        log(obs.LOG_WARNING, L("no_base") .. cfg.base)
        return nil
    end
    if kind == "last" then
        local last, last_nr = last_episode(cfg, dirs)
        if last ~= nil then
            local root = join(cfg.base, last)
            return open_target(cfg, { root = root, dir = recordings_dir(cfg, root), name = last, nr = last_nr,
                                      project = project_in(root) })
        end
    end
    local name, nr = next_episode(cfg, dirs)
    if name == "" then
        return nil
    end
    local root = join(cfg.base, name)
    if obs.os_mkdirs(root) < 0 then
        log(obs.LOG_WARNING, "Studio-HD: mkdir failed: " .. root)
        return nil
    end
    for _, f in ipairs(cfg.folders) do
        obs.os_mkdirs(join(root, f))
    end
    local dir = join(root, cfg.recordings)
    if list_dir(dir, true) == nil or not write_episode(cfg, root, nr, title) then
        log(obs.LOG_WARNING, "Studio-HD: cannot write to " .. root)
        return nil
    end
    episode = { root = root, dir = dir, name = name }
    title_used = true
    if settings_ref ~= nil then
        obs.obs_data_set_string(settings_ref, "last", name)
    end
    log(obs.LOG_INFO, "Studio-HD: " .. root)
    return episode
end

-- Przycisk albo klawisz „Nagraj…”. W trakcie nagrywania nic nie robi – przypadkowe naciśnięcie nie przerwie filmu.
local function record(kind, choice)
    if obs.obs_frontend_recording_active() then
        return
    end
    request = { kind = kind, at = obs.obs_get_video_frame_time(), choice = choice }
    obs.obs_frontend_recording_start()
end

-- ---------------------------------------------------------------- okno wyboru projektu (Studio-HD --obs-pick)

if ffi_ok then
    ffi.cdef([[
        typedef struct { uint32_t cb; void *reserved, *desktop, *title; uint32_t x, y, w, h, cw, ch, fill, flags;
                         uint16_t show, reserved2; void *reserved3, *in, *out, *err; } shd_startup;
        typedef struct { void *process, *thread; uint32_t pid, tid; } shd_process;
        int MultiByteToWideChar(uint32_t, uint32_t, const char *, int, wchar_t *, int);
        int CreateProcessW(const wchar_t *, wchar_t *, void *, void *, int, uint32_t, void *, const wchar_t *,
                           shd_startup *, shd_process *);
        uint32_t WaitForSingleObject(void *, uint32_t);
        int GetExitCodeProcess(void *, uint32_t *);
        int CloseHandle(void *);
    ]])
end

local function wide(s)
    local n = ffi.C.MultiByteToWideChar(65001, 0, s, -1, nil, 0)
    local buf = ffi.new("wchar_t[?]", n)
    ffi.C.MultiByteToWideChar(65001, 0, s, -1, buf, n)
    return buf
end

local function read_choice()
    if not obs.os_file_exists(here .. CHOICE_FILE) then
        return nil
    end
    local d = obs.obs_data_create_from_json_file(here .. CHOICE_FILE)
    if d == nil then
        return nil
    end
    local function s(key) return obs.obs_data_get_string(d, key) or "" end
    local t = { root = s("root"), dir = s("dir"), name = s("name"), nr = obs.obs_data_get_int(d, "nr"),
                project = s("project") }
    if t.project == "" then
        t.project = nil
    end
    local ok = s("format") == "studiohd-obs-choice" and t.root ~= "" and t.dir ~= "" and t.name ~= ""
    obs.obs_data_release(d)
    return ok and t or nil
end

local function close_picker()
    obs.timer_remove(check_picker)
    if picker ~= nil then
        ffi.C.CloseHandle(picker)
        picker = nil
    end
end

-- Okno zamknięte? Kod wyjścia mówi, co dalej. Gdy okno nie zadziałało, nagranie i tak rusza – do ostatniego odcinka.
function check_picker()
    if picker == nil or ffi.C.WaitForSingleObject(picker, 0) ~= 0 then
        return
    end
    local out = ffi.new("uint32_t[1]")
    ffi.C.GetExitCodeProcess(picker, out)
    local code = tonumber(out[0])
    close_picker()
    if code == PICK_CANCEL then
        return
    elseif code == PICK_EMPTY then
        record("new")
        return
    end
    local choice = code == 0 and read_choice() or nil
    if choice ~= nil then
        record("pick", choice)
    else
        log(obs.LOG_WARNING, "Studio-HD: project window failed, exit code " .. tostring(code))
        record("last")
    end
end

local function pick()
    if picker ~= nil or obs.obs_frontend_recording_active() then
        return
    end
    local cfg = read_config()
    local p = cfg ~= nil and cfg.picker or nil
    if p ~= nil and ffi_ok then
        local si, pi = ffi.new("shd_startup"), ffi.new("shd_process")
        si.cb = ffi.sizeof(si)
        local CREATE_NO_WINDOW = 0x08000000
        if ffi.C.CreateProcessW(wide(p.exe), wide('"' .. p.exe .. '" ' .. p.args), nil, nil, 0, CREATE_NO_WINDOW, nil,
                                wide(p.cwd), si, pi) ~= 0 then
            ffi.C.CloseHandle(pi.thread)
            picker = pi.process
            obs.timer_add(check_picker, PICK_POLL_MS)
            return
        end
        log(obs.LOG_WARNING, "Studio-HD: cannot start " .. p.exe)
    end
    record("last")
end

-- ---------------------------------------------------------------- podmiana folderu nagrań w OBS

local function restore_output()
    obs.timer_remove(restore_output)
    if saved == nil then
        return
    end
    local c = obs.obs_frontend_get_profile_config()
    for _, k in ipairs(saved) do
        if k.value ~= nil then
            obs.config_set_string(c, k.section, k.key, k.value)
        else
            obs.config_remove_value(c, k.section, k.key)
        end
    end
    saved = nil
end

local function redirect_output(ep)
    local c = obs.obs_frontend_get_profile_config()
    if c == nil then
        return
    end
    local format = ep.name:gsub("%%", "%%%%")
    local keys = {
        { "SimpleOutput", "FilePath", ep.dir }, { "AdvOut", "RecFilePath", ep.dir },
        { "AdvOut", "FFFilePath", ep.dir }, { "Output", "FilenameFormatting", format },
    }
    restore_output()
    saved = {}
    for _, k in ipairs(keys) do
        local old = nil
        if obs.config_has_user_value(c, k[1], k[2]) then
            old = obs.config_get_string(c, k[1], k[2])
        end
        saved[#saved + 1] = { section = k[1], key = k[2], value = old }
        obs.config_set_string(c, k[1], k[2], k[3])
    end
    obs.timer_add(restore_output, RESTORE_MS)
end

-- ---------------------------------------------------------------- znaczniki

local function sidecar(path)
    return (path:gsub("%.[^%./\\]+$", "")) .. MARKERS_SUFFIX
end

local function fps()
    local ovi = obs.obs_video_info()
    if obs.obs_get_video_info(ovi) and ovi.fps_den > 0 and ovi.fps_num > 0 then
        return ovi.fps_num / ovi.fps_den
    end
    return 60
end

-- Sekundy nagrania bez pauz (od startu, także po podziale na pliki).
local function elapsed()
    local now = rec.paused_at or obs.obs_get_video_frame_time()
    return math.max(0, (now - rec.start) / 1e9 - rec.paused)
end

local function round_ms(t)
    return math.floor(math.max(0, t) * 1000 + 0.5) / 1000
end

local function save_markers()
    if #rec.markers == 0 and rec.project == nil then
        return
    end
    local d = obs.obs_data_create()
    obs.obs_data_set_string(d, "format", "studiohd-obs-markers")
    obs.obs_data_set_int(d, "version", VERSION)
    obs.obs_data_set_string(d, "recording", rec.path:match("[^/\\]+$") or rec.path)
    if rec.project ~= nil then                          -- materiał do istniejącego projektu – Studio-HD go zaproponuje
        obs.obs_data_set_string(d, "project", rec.project)
    end
    local arr = obs.obs_data_array_create()
    for _, m in ipairs(rec.markers) do
        local it = obs.obs_data_create()
        obs.obs_data_set_string(it, "kind", m.kind)
        obs.obs_data_set_double(it, "time", round_ms(m.time - rec.base))
        if m.stop ~= nil then
            obs.obs_data_set_double(it, "end", round_ms(m.stop - rec.base))
        end
        obs.obs_data_array_push_back(arr, it)
        obs.obs_data_release(it)
    end
    obs.obs_data_set_array(d, "markers", arr)
    obs.obs_data_array_release(arr)
    if not obs.obs_data_save_json(d, sidecar(rec.path)) then
        log(obs.LOG_WARNING, "Studio-HD: cannot write " .. sidecar(rec.path))
    end
    obs.obs_data_release(d)
end

local function add_marker(kind)
    if rec == nil then
        return
    end
    local t = elapsed()
    if kind == "highlight" and rec.open ~= nil then
        rec.open.stop = t
        rec.open = nil
    else
        local m = { kind = kind, time = t }
        rec.markers[#rec.markers + 1] = m
        if kind == "highlight" then
            rec.open = m
        end
    end
    save_markers()
    log(obs.LOG_INFO, string.format("Studio-HD: %s %.2f s", kind, t - rec.base))
end

-- OBS zaczął następny plik (dzielenie nagrania): czasy w nowym pliku liczą się od zera. Klawisz bywa szybszy niż
-- koder, więc znacznik „zza” miejsca podziału przechodzi do nowego pliku.
local function on_file_changed(cd)
    if rec == nil then
        return
    end
    local cut = rec.frames0 + obs.obs_output_get_total_frames(rec.output) / rec.fps
    local old, new, open = {}, {}, nil
    for _, m in ipairs(rec.markers) do
        if m.time >= cut then
            new[#new + 1] = m
            if m == rec.open then
                open = m
            end
        elseif m == rec.open or (m.stop ~= nil and m.stop > cut) then     -- highlight przez granicę plików
            local rest = { kind = m.kind, time = cut, stop = m.stop }
            if m == rec.open then
                open = rest
            end
            m.stop = cut
            old[#old + 1] = m
            new[#new + 1] = rest
        else
            old[#old + 1] = m
        end
    end
    rec.markers = old
    save_markers()
    rec.markers, rec.open, rec.base = new, open, cut
    rec.path = obs.calldata_string(cd, "next_file")
    save_markers()
end

local function stop_recording()
    if rec == nil then
        return
    end
    save_markers()
    obs.signal_handler_disconnect(obs.obs_output_get_signal_handler(rec.output), "file_changed", on_file_changed)
    obs.obs_output_release(rec.output)
    rec = nil
end

-- ``resumed`` – skrypt wczytany w trakcie nagrywania: początek wyliczany z liczby zapisanych klatek.
local function start_recording(resumed)
    stop_recording()
    local out = obs.obs_frontend_get_recording_output()
    if out == nil then
        return
    end
    local s = obs.obs_output_get_settings(out)
    local path = obs.obs_data_get_string(s, "path")
    if path == nil or path == "" then
        path = obs.obs_data_get_string(s, "url")           -- własne wyjście FFmpeg
    end
    obs.obs_data_release(s)
    if path == nil or path == "" or path:match("^%a[%a%d]+://") then
        obs.obs_output_release(out)
        return
    end
    rec = { output = out, path = path, start = obs.obs_get_video_frame_time(), paused = 0, paused_at = nil,
            base = 0, frames0 = 0, fps = fps(), markers = {}, open = nil }
    if resumed then
        rec.start = rec.start - obs.obs_output_get_total_frames(out) / rec.fps * 1e9
        if obs.obs_frontend_recording_paused() then
            rec.paused_at = obs.obs_get_video_frame_time()
        end
        local d = obs.os_file_exists(sidecar(path)) and obs.obs_data_create_from_json_file(sidecar(path)) or nil
        local arr = d and obs.obs_data_get_array(d, "markers") or nil
        if arr ~= nil then
            for i = 0, obs.obs_data_array_count(arr) - 1 do
                local it = obs.obs_data_array_item(arr, i)
                local stop = obs.obs_data_has_user_value(it, "end") and obs.obs_data_get_double(it, "end") or nil
                rec.markers[#rec.markers + 1] = { kind = obs.obs_data_get_string(it, "kind"),
                                                  time = obs.obs_data_get_double(it, "time"), stop = stop }
                obs.obs_data_release(it)
            end
            obs.obs_data_array_release(arr)
        end
        if d ~= nil then
            local project = obs.obs_data_get_string(d, "project") or ""
            rec.project = project ~= "" and project or nil
            obs.obs_data_release(d)
        end
    end
    obs.signal_handler_connect(obs.obs_output_get_signal_handler(out), "file_changed", on_file_changed)
end

-- ---------------------------------------------------------------- zdarzenia OBS-a

local function handle_event(event)
    if event == obs.OBS_FRONTEND_EVENT_RECORDING_STARTING then
        target = nil
        target = prepare_episode()
        if target ~= nil then
            redirect_output(target)
        end
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_STARTED then
        restore_output()
        request = nil
        start_recording(false)
        if rec ~= nil and target ~= nil and target.project ~= nil then
            rec.project = target.project
            save_markers()
        end
        if title_used and title ~= "" and settings_ref ~= nil then       -- tytuł dotyczył tego odcinka
            title = ""
            obs.obs_data_set_string(settings_ref, "title", "")
        end
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_PAUSED then
        if rec ~= nil and rec.paused_at == nil then
            rec.paused_at = obs.obs_get_video_frame_time()
        end
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_UNPAUSED then
        if rec ~= nil and rec.paused_at ~= nil then
            rec.paused = rec.paused + (obs.obs_get_video_frame_time() - rec.paused_at) / 1e9
            rec.paused_at = nil
        end
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_STOPPED then
        restore_output()
        stop_recording()
    end
end

-- Błąd skryptu nie może przeszkodzić w nagrywaniu: ustawienia OBS-a wracają, a błąd trafia do dziennika.
local function on_event(event)
    local ok, err = pcall(handle_event, event)
    if not ok then
        log(obs.LOG_WARNING, "Studio-HD: " .. tostring(err))
        pcall(restore_output)
    end
end

-- ---------------------------------------------------------------- skrypt w OBS

function script_description()
    return "<b>Studio-HD</b><br>" .. L("about")
end

local function status_text()
    if saved ~= nil and episode ~= nil then             -- start w toku
        return L("recording") .. episode.dir
    elseif rec ~= nil then
        return L("recording") .. (rec.path:match("^(.*)[/\\]") or rec.path)
    elseif picker ~= nil then
        return L("picking")
    end
    local cfg = read_config()
    if cfg == nil or not cfg.episodes or cfg.base == "" then
        return L("no_config")
    end
    local dirs = list_dir(cfg.base, true)
    if dirs == nil then
        return L("no_base") .. cfg.base
    end
    return L("next") .. next_episode(cfg, dirs) .. "\n" .. cfg.base
end

-- Przycisk działa w wątku okna, więc start nagrywania (i podmiana folderu) dzieje się jeszcze w trakcie kliknięcia.
local function on_button(run, arg)
    return function(props)
        run(arg)
        obs.obs_property_set_description(obs.obs_properties_get(props, "status"), status_text())
        return true
    end
end

function script_properties()
    local p = obs.obs_properties_create()
    obs.obs_properties_add_button(p, "record_new", L("button_new"), on_button(record, "new"))
    obs.obs_properties_add_button(p, "record_last", L("button_last"), on_button(pick))
    local m = obs.obs_properties_add_list(p, "mode", L("mode"), obs.OBS_COMBO_TYPE_LIST, obs.OBS_COMBO_FORMAT_STRING)
    obs.obs_property_list_add_string(m, L("mode_each"), "each")
    obs.obs_property_list_add_string(m, L("mode_same"), "same")
    obs.obs_property_list_add_string(m, L("mode_off"), "off")
    obs.obs_properties_add_text(p, "title", L("title"), obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_text(p, "status", status_text(), obs.OBS_TEXT_INFO)
    return p
end

function script_defaults(settings)
    obs.obs_data_set_default_string(settings, "mode", "each")
end

function script_update(settings)
    mode = obs.obs_data_get_string(settings, "mode")
    title = obs.obs_data_get_string(settings, "title") or ""
end

function script_load(settings)
    settings_ref = settings
    local actions = {
        { "marker", add_marker, "marker" }, { "highlight", add_marker, "highlight" }, { "chapter", add_marker, "chapter" },
        { "record_new", record, "new" }, { "record_last", pick },
    }
    for _, a in ipairs(actions) do
        local kind, run, arg = a[1], a[2], a[3]
        local id = obs.obs_hotkey_register_frontend("studiohd_" .. kind, L(kind), function(pressed)
            if pressed then
                run(arg)
            end
        end)
        hotkeys[kind] = id
        local keys = obs.obs_data_get_array(settings, "hotkey_" .. kind)
        obs.obs_hotkey_load(id, keys)
        obs.obs_data_array_release(keys)
    end
    obs.obs_frontend_add_event_callback(on_event)
    if obs.obs_frontend_recording_active() then
        start_recording(true)
    end
end

function script_save(settings)
    for kind, id in pairs(hotkeys) do
        local keys = obs.obs_hotkey_save(id)
        obs.obs_data_set_array(settings, "hotkey_" .. kind, keys)
        obs.obs_data_array_release(keys)
    end
end

function script_unload()
    close_picker()
    restore_output()
    stop_recording()
end

here = script_path()
do      -- język przed script_load: nazwy klawiszy rejestrują się tylko raz
    local ok, cfg = pcall(read_config)
    if ok and cfg ~= nil and TEXTS[cfg.lang] ~= nil then
        lang = cfg.lang
    end
end
