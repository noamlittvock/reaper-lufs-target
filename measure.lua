-- measure.lua
-- ReaScript: Measures integrated LUFS for a named track via offline loudness analysis.
-- Uses file-based IPC: reads args from tmp/args.json, writes result to tmp/result.json.

local json_path_args = reaper.GetResourcePath() .. "/Scripts/lufs-target/tmp/args.json"
local json_path_result = reaper.GetResourcePath() .. "/Scripts/lufs-target/tmp/result.json"

-- Minimal JSON helpers (no external deps)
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

local function measure_lufs(track)
  -- Use SWS/BR: Analyze loudness if available, otherwise use render-based approach

  -- Method: Use Reaper's built-in loudness analysis via the API
  -- reaper.NF_AnalyzeTakeLoudness is available in SWS v2.12.1+
  -- For track-level, we analyze all items on the track

  local num_items = reaper.CountTrackMediaItems(track)
  if num_items == 0 then
    return nil, "No media items on track"
  end

  -- Try NF_AnalyzeTakeLoudness (SWS extension)
  if reaper.NF_AnalyzeTakeLoudness2 then
    local total_lufs = -150
    local has_measurement = false

    for i = 0, num_items - 1 do
      local item = reaper.GetTrackMediaItem(track, i)
      local take = reaper.GetActiveTake(item)
      if take then
        local lufs_integrated = reaper.NF_AnalyzeTakeLoudness2(take, false)
        if lufs_integrated and lufs_integrated > -150 then
          -- Rough combination: for single-item tracks this is exact
          -- For multi-item, this is an approximation (takes loudest)
          if lufs_integrated > total_lufs then
            total_lufs = lufs_integrated
            has_measurement = true
          end
        end
      end
    end

    if has_measurement then
      -- Apply track fader offset to get effective LUFS
      local fader_db = get_track_fader_db(track)
      return total_lufs + fader_db, nil
    end
  end

  -- Fallback: use NF_GetMediaItemMaxPeak and estimate, or action-based approach
  -- Action 41726: "Track: Show track loudness statistics" - but this opens a dialog

  -- Final fallback: use render to get LUFS
  -- We render the track solo'd to a temp file, then analyze
  return nil, "SWS extension with NF_AnalyzeTakeLoudness2 required. Install SWS: https://www.sws-extension.org/"
end

-- Main
local args_raw = read_file(json_path_args)
if not args_raw then
  write_file(json_path_result, '{"error": "Cannot read args file at ' .. json_path_args .. '"}')
  return
end

local track_name = parse_json_string(args_raw, "track")
if not track_name then
  write_file(json_path_result, '{"error": "No track name in args"}')
  return
end

local track = find_track_by_name(track_name)
if not track then
  write_file(json_path_result, '{"error": "Track not found: ' .. track_name .. '"}')
  return
end

local fader_db = get_track_fader_db(track)
local lufs, err = measure_lufs(track)

if not lufs then
  write_file(json_path_result, '{"error": "' .. (err or "Unknown measurement error") .. '"}')
  return
end

local result = string.format(
  '{"track": "%s", "lufs_current": %.1f, "fader_db": %.2f}',
  track_name, lufs, fader_db
)
write_file(json_path_result, result)
reaper.ShowConsoleMsg("measure.lua: " .. result .. "\n")
