-- Studio-HD – znaczniki i odcinki prosto z OBS-a (GPL-3.0-or-later)
--
-- Dodaj ten plik w OBS: Narzędzia -> Skrypty -> „+”, potem ustaw klawisze w Ustawienia -> Skróty klawiszowe.
-- Plik jest nadpisywany przez Studio-HD przy aktualizacji programu – nie zmieniaj go ręcznie.
--
-- Co robi:
--   * klawisz w trakcie nagrywania zapisuje znacznik w pliku „<nagranie>.studiohd.json” obok filmu,
--   * start nagrywania zakłada folder odcinka z następnym numerem (szablon i folder bazowy ze Studio-HD)
--     i kieruje do niego to jedno nagranie; ustawienia OBS-a zaraz po starcie wracają do poprzednich.
-- Format plików opisuje studio_hd/core/obs_bridge.py.
--
-- Uwaga dla zmian: klawisze działają w wątku skryptów OBS-a, zdarzenia w wątku okna. W obsłudze klawiszy nie wolno
-- wołać obs_frontend_* – czekałyby na okno, a okno mogłoby czekać na skrypt.

local obs = obslua

local CONFIG_FILE = "studio-hd-obs.json"
local EPISODE_FILE = "studiohd-odcinek.json"
local MARKERS_SUFFIX = ".studiohd.json"
local VERSION = 1
local RESTORE_MS = 10000        -- nagrywanie nie ruszyło (błąd) – po tym czasie oddajemy ustawienia OBS-a
local VIDEO_EXT = { mkv = true, mp4 = true, mov = true, flv = true, ts = true, m4v = true, avi = true, webm = true }

local TEXTS = {
    pl = {
        marker = "Studio-HD: znacznik",
        highlight = "Studio-HD: highlight – początek / koniec",
        chapter = "Studio-HD: rozdział",
        about = "Znaczniki i odcinki dla Studio-HD. Klawisze ustawisz w: Ustawienia → Skróty klawiszowe (szukaj „Studio-HD”).",
        mode = "Folder odcinka",
        mode_each = "Nowy odcinek przy każdym nagraniu",
        mode_same = "Kolejne nagrania do tego samego odcinka",
        mode_off = "Nie zakładaj (tylko znaczniki)",
        title = "Tytuł następnego odcinka",
        new = "Zacznij nowy odcinek od następnego nagrania",
        next = "Następne nagranie trafi do: ",
        no_config = "Foldery odcinków są wyłączone. Włączysz je w Studio-HD: Ustawienia → OBS.",
        no_base = "Folder bazowy nie istnieje: ",
    },
    en = {
        marker = "Studio-HD: marker",
        highlight = "Studio-HD: highlight – start / end",
        chapter = "Studio-HD: chapter",
        about = "Markers and episodes for Studio-HD. Set the keys in Settings → Hotkeys (search for “Studio-HD”).",
        mode = "Episode folder",
        mode_each = "New episode for every recording",
        mode_same = "Keep recording into the same episode",
        mode_off = "Don't create (markers only)",
        title = "Title of the next episode",
        new = "Start a new episode with the next recording",
        next = "The next recording goes to: ",
        no_config = "Episode folders are off. Turn them on in Studio-HD: Settings → OBS.",
        no_base = "The base folder does not exist: ",
    },
}

local here = ""                 -- folder skryptu
local lang = "pl"
local settings_ref = nil        -- ustawienia skryptu w OBS (klawisze, tryb, tytuł)
local mode, title = "each", ""
local hotkeys = {}              -- rodzaj znacznika -> id skrótu
local saved = nil               -- ustawienia OBS-a podmienione na czas startu nagrywania
local episode = nil             -- odcinek tej sesji (tryb „same”): { dir, name }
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

-- Odcinek założony przez skrypt, w którym nic nie nagrano (np. nieudany start) – jego numer używamy ponownie.
local function is_unused(cfg, dir)
    if not obs.os_file_exists(join(dir, EPISODE_FILE)) then
        return false
    end
    for _, f in ipairs(list_dir(dir, false) or {}) do
        if extension(f) == "shd" then
            return false
        end
    end
    for _, f in ipairs(list_dir(join(dir, cfg.recordings), false) or {}) do
        if VIDEO_EXT[extension(f)] then
            return false
        end
    end
    return true
end

-- Nazwa i numer następnego odcinka: największy istniejący numer + 1 (jak w Studio-HD).
local function next_episode(cfg, dirs)
    if cfg.number_pattern == "" then
        return render_name(cfg, nil), nil
    end
    local best, best_name = 0, nil
    for _, n in ipairs(dirs) do
        local v = tonumber(ascii_lower(n):match(cfg.number_pattern) or "")
        if v ~= nil and v >= best then
            best, best_name = v, n
        end
    end
    if best_name ~= nil and is_unused(cfg, join(cfg.base, best_name)) then
        return best_name, best
    end
    return render_name(cfg, best + 1), best + 1
end

local function write_episode(cfg, dir, nr)
    local d = obs.obs_data_create()
    obs.obs_data_set_string(d, "format", "studiohd-obs-episode")
    obs.obs_data_set_int(d, "version", VERSION)
    obs.obs_data_set_string(d, "template", cfg.template)
    obs.obs_data_set_int(d, "nr", nr or -1)
    obs.obs_data_set_string(d, "title", title)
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

-- Folder na to nagranie: { dir = folder nagrań, name = nazwa pliku } albo nil (nagrywaj po staremu).
local function prepare_episode()
    if mode == "off" then
        return nil
    end
    local cfg = read_config()
    if cfg == nil or not cfg.episodes or cfg.base == "" then
        return nil
    end
    if mode == "same" and episode ~= nil and list_dir(episode.dir, true) ~= nil then
        return episode
    end
    local dirs = list_dir(cfg.base, true)
    if dirs == nil then
        log(obs.LOG_WARNING, L("no_base") .. cfg.base)
        return nil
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
    if list_dir(dir, true) == nil or not write_episode(cfg, root, nr) then
        log(obs.LOG_WARNING, "Studio-HD: cannot write to " .. root)
        return nil
    end
    episode = { dir = dir, name = name }
    log(obs.LOG_INFO, "Studio-HD: " .. root)
    return episode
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
    if #rec.markers == 0 then
        return
    end
    local d = obs.obs_data_create()
    obs.obs_data_set_string(d, "format", "studiohd-obs-markers")
    obs.obs_data_set_int(d, "version", VERSION)
    obs.obs_data_set_string(d, "recording", rec.path:match("[^/\\]+$") or rec.path)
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
            obs.obs_data_release(d)
        end
    end
    obs.signal_handler_connect(obs.obs_output_get_signal_handler(out), "file_changed", on_file_changed)
end

-- ---------------------------------------------------------------- zdarzenia OBS-a

local function handle_event(event)
    if event == obs.OBS_FRONTEND_EVENT_RECORDING_STARTING then
        local ep = prepare_episode()
        if ep ~= nil then
            redirect_output(ep)
        end
    elseif event == obs.OBS_FRONTEND_EVENT_RECORDING_STARTED then
        local redirected = saved ~= nil
        restore_output()
        start_recording(false)
        if redirected and title ~= "" and settings_ref ~= nil then       -- tytuł dotyczył tego odcinka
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
    local cfg = read_config()
    if cfg == nil or not cfg.episodes or cfg.base == "" then
        return L("no_config")
    end
    local dirs = list_dir(cfg.base, true)
    if dirs == nil then
        return L("no_base") .. cfg.base
    end
    if mode == "off" then
        return ""
    end
    if mode == "same" and episode ~= nil then
        return L("next") .. episode.dir
    end
    return L("next") .. join(join(cfg.base, (next_episode(cfg, dirs))), cfg.recordings)
end

function script_properties()
    local p = obs.obs_properties_create()
    local m = obs.obs_properties_add_list(p, "mode", L("mode"), obs.OBS_COMBO_TYPE_LIST, obs.OBS_COMBO_FORMAT_STRING)
    obs.obs_property_list_add_string(m, L("mode_each"), "each")
    obs.obs_property_list_add_string(m, L("mode_same"), "same")
    obs.obs_property_list_add_string(m, L("mode_off"), "off")
    obs.obs_properties_add_text(p, "title", L("title"), obs.OBS_TEXT_DEFAULT)
    obs.obs_properties_add_button(p, "new_episode", L("new"), function()
        episode = nil
        return false
    end)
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
    for _, kind in ipairs({ "marker", "highlight", "chapter" }) do
        local id = obs.obs_hotkey_register_frontend("studiohd_" .. kind, L(kind), function(pressed)
            if pressed then
                add_marker(kind)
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
