-- adjust.lua
-- ReaScript: Adjusts track fader by a dB delta.
-- Uses file-based IPC: reads args from tmp/args.json, writes result to tmp/result.json.

local json_path_args = reaper.GetResourcePath() .. "/Scripts/lufs-target/tmp/args.json"
local json_path_result = reaper.GetResourcePath() .. "/Scripts/lufs-target/tmp/result.json"

local function read_file(path)
  local f = io.open(path, "r")
  if not f then return nil end
  local content = f:read("*a")
  f:close()
  return content
end

local function write_file(path, content)
  local f = io.open(path, "w")
  if not f then
    reaper.ShowConsoleMsg("ERROR: Cannot write to " .. path .. "\n")
    return false
  end
  f:write(content)
  f:close()
  return true
end

local function parse_json_string(s, key)
  local pattern = '"' .. key .. '"%s*:%s*"([^"]*)"'
  return s:match(pattern)
end

local function parse_json_number(s, key)
  local pattern = '"' .. key .. '"%s*:%s*([%-]?%d+%.?%d*)'
  local val = s:match(pattern)
  return val and tonumber(val) or nil
end

local function find_track_by_name(name)
  local num_tracks = reaper.CountTracks(0)
  for i = 0, num_tracks - 1 do
    local track = reaper.GetTrack(0, i)
    local _, track_name = reaper.GetTrackName(track)
    if track_name == name then
      return track
    end
  end
  return nil
end

local function get_track_fader_db(track)
  local vol = reaper.GetMediaTrackInfo_Value(track, "D_VOL")
  if vol <= 0 then return -150 end
  return 20 * math.log(vol, 10)
end

local function db_to_vol(db)
  return 10 ^ (db / 20)
end

-- Main
local args_raw = read_file(json_path_args)
if not args_raw then
  write_file(json_path_result, '{"error": "Cannot read args file"}')
  return
end

local track_name = parse_json_string(args_raw, "track")
local delta_db = parse_json_number(args_raw, "delta_db")

if not track_name then
  write_file(json_path_result, '{"error": "No track name in args"}')
  return
end

if not delta_db then
  write_file(json_path_result, '{"error": "No delta_db in args"}')
  return
end

local track = find_track_by_name(track_name)
if not track then
  write_file(json_path_result, '{"error": "Track not found: ' .. track_name .. '"}')
  return
end

local old_db = get_track_fader_db(track)
local new_db = old_db + delta_db

-- Clamp to Reaper's fader range (~-150 to +12 dB)
if new_db > 12 then new_db = 12 end
if new_db < -150 then new_db = -150 end

local new_vol = db_to_vol(new_db)
reaper.SetMediaTrackInfo_Value(track, "D_VOL", new_vol)

local result = string.format(
  '{"track": "%s", "fader_db_new": %.2f, "adjusted_by": %.2f}',
  track_name, new_db, delta_db
)
write_file(json_path_result, result)
reaper.ShowConsoleMsg("adjust.lua: " .. result .. "\n")
