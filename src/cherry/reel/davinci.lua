-- CHERRY Reel: builds the edit inside DaVinci Resolve.
-- Run from Workspace > Scripts. The job above this line is written by CHERRY.

local report = {}
local function note(text)
  report[#report + 1] = text
  print("CHERRY Reel: " .. text)
end

local function save_report(status)
  local file = io.open(JOB.report, "w")
  if file then
    file:write(status .. "\n" .. table.concat(report, "\n") .. "\n")
    file:close()
  end
end

-- One effect failing must not lose the rest of the edit.
local problems = {}
local function try(label, work)
  local ok, err = pcall(work)
  if not ok and not problems[label] then
    problems[label] = true
    note("could not apply " .. label .. ": " .. tostring(err))
  end
  return ok
end

local resolve = resolve or (Resolve and Resolve())
assert(resolve, "Run this from inside DaVinci Resolve: Workspace > Scripts.")
local manager = resolve:GetProjectManager()
if manager:GetCurrentProject() then manager:SaveProject() end

local project
local name = JOB.name
for attempt = 1, 20 do
  project = manager:CreateProject(attempt == 1 and name or (name .. " " .. attempt))
  if project then break end
end
if not project then
  note("a new project could not be created")
  save_report("FAILED")
  return
end
note("project: " .. project:GetName())
project:SetSetting("timelineResolutionWidth", tostring(JOB.width))
project:SetSetting("timelineResolutionHeight", tostring(JOB.height))
project:SetSetting("timelineFrameRate", tostring(JOB.fps))
project:SetSetting("timelineOutputResolutionWidth", tostring(JOB.width))
project:SetSetting("timelineOutputResolutionHeight", tostring(JOB.height))

local pool = project:GetMediaPool()
local function import(path)
  local items = pool:ImportMedia({ path })
  assert(items and items[1], "could not import " .. path)
  return items[1]
end

local clips = {}
for index, path in ipairs(JOB.clips) do clips[index] = import(path) end
local music = import(JOB.music)

local timeline = pool:CreateEmptyTimeline(JOB.name)
assert(timeline, "could not create the timeline")
project:SetCurrentTimeline(timeline)
local origin = timeline:GetStartFrame()

local items = {}
local rays_clip
for _, shot in ipairs(JOB.shots) do
  if shot.accent == "rays" then rays_clip = import(JOB.rays) break end
end
if rays_clip then timeline:AddTrack("video") end
for number, shot in ipairs(JOB.shots) do
  local source = clips[shot.clip]
  local rate = tonumber(source:GetClipProperty("FPS")) or JOB.fps
  if shot.photo then rate = JOB.fps end
  local first = math.floor(shot.offset * rate + 0.5)
  local added = pool:AppendToTimeline({ {
    mediaPoolItem = source,
    startFrame = first,
    endFrame = first + math.floor(shot.frames / JOB.fps * rate + 0.5),
    mediaType = 1,
    trackIndex = 1,
    recordFrame = origin + shot.at,
  } })
  items[number] = added and added[1]
  if not items[number] then note("shot " .. number .. " could not be placed") end
end

local rays_items = {}
if rays_clip then
  for number, shot in ipairs(JOB.shots) do
    if shot.accent == "rays" then
      local added = pool:AppendToTimeline({ {
        mediaPoolItem = rays_clip,
        startFrame = 0,
        endFrame = math.min(shot.frames, 18),
        mediaType = 1,
        trackIndex = 2,
        recordFrame = origin + shot.at,
      } })
      rays_items[#rays_items + 1] = added and added[1]
    end
  end
end

local sound_rate = JOB.fps
pool:AppendToTimeline({ {
  mediaPoolItem = music,
  startFrame = 0,
  endFrame = math.floor(JOB.frames / JOB.fps * sound_rate + 0.5),
  mediaType = 2,
  trackIndex = 1,
  recordFrame = origin,
} })

for _, beat in ipairs(JOB.beats) do
  timeline:AddMarker(beat, "Red", "beat", "", 1)
end

local function keys(comp, tool, input, points)
  tool[input] = comp:BezierSpline({})
  for _, point in ipairs(points) do tool[input][point[1]] = point[2] end
end

local function decorate(comp, shot)
  local media = comp:FindTool("MediaIn1")
  local out = comp:FindTool("MediaOut1")
  assert(media and out, "the shot has no Fusion input or output")
  local base = comp:GetAttrs().COMPN_RenderStart or 0
  local last = shot.frames - 1
  local function at(frame) return base + math.max(0, math.min(last, frame)) end
  local image = media

  local function chain(tool_name)
    local tool = comp:AddTool(tool_name, -32768, -32768)
    assert(tool, "tool " .. tool_name .. " is not available")
    tool.Input = image.Output
    image = tool
    return tool
  end

  try("zoom punch", function()
    local move = chain("Transform")
    keys(comp, move, "Size", {
      { at(0), 1 + shot.kick }, { at(7), 1.015 }, { at(last), 1.03 } })
  end)

  if shot.accent == "flash" then
    try("flash", function()
      local light = chain("BrightnessContrast")
      keys(comp, light, "Gain", { { at(0), 2.4 }, { at(6), 1.0 } })
    end)
  elseif shot.accent == "invert" then
    try("negative frame", function()
      local negative = comp:AddTool("Custom", -32768, -32768)
      negative.Image1 = image.Output
      negative.RedExpression = "1-c1"
      negative.GreenExpression = "1-c2"
      negative.BlueExpression = "1-c3"
      keys(comp, negative, "Blend", { { at(0), 1 }, { at(2), 1 }, { at(3), 0 } })
      image = negative
    end)
  elseif shot.accent == "glitch" then
    try("glitch", function()
      local shake = chain("Transform")
      shake.Center = comp:Path({})
      local offsets = { 0.04, -0.03, 0.02, -0.01, 0 }
      for step, shift in ipairs(offsets) do
        shake.Center[at((step - 1))] = { 0.5 + shift, 0.5 }
      end
    end)
  elseif shot.accent == "inset" then
    try("framed inset", function()
      local source = image
      local blur = comp:AddTool("Blur", -32768, -32768)
      blur.Input = source.Output
      blur.XBlurSize = 25
      local soft = comp:AddTool("BrightnessContrast", -32768, -32768)
      soft.Input = blur.Output
      soft.Lift = 0.16
      local frame = comp:AddTool("Merge", -32768, -32768)
      frame.Background = soft.Output
      frame.Foreground = source.Output
      frame.Size = 0.78
      image = frame
    end)
  end

  for _, text in ipairs(shot.texts) do
    try("text", function()
      local words = comp:AddTool("TextPlus", -32768, -32768)
      words.StyledText = text.words
      words.Font = text.font
      words.Style = text.style
      words.Size = text.size
      words.Center = { text.x, text.y }
      words.Red1, words.Green1, words.Blue1 = text.red, text.green, text.blue
      if text.outline then
        words.Enabled1 = 0
        words.Enabled2 = 1
        words.ElementShape2 = 1
        words.Thickness2 = 0.06
        words.Red2, words.Green2, words.Blue2 = text.red, text.green, text.blue
      end
      if text.typed then
        keys(comp, words, "End", {
          { at(0), math.min(1, text.typed[1]) }, { at(last), math.min(1, text.typed[2]) } })
      end
      local layer = words
      if text.glow then
        local glow = comp:AddTool("SoftGlow", -32768, -32768)
        glow.Input = words.Output
        glow.Gain = 1.2
        glow.XGlowSize = 14
        layer = glow
      end
      local merge = comp:AddTool("Merge", -32768, -32768)
      merge.Background = image.Output
      merge.Foreground = layer.Output
      if text.scale then
        keys(comp, merge, "Size", {
          { at(text.scale[1]), text.scale[2] }, { at(text.scale[3]), text.scale[4] } })
      end
      if text.flashes then
        local points = { { at(0), 0 } }
        for _, frame in ipairs(text.flashes) do
          points[#points + 1] = { at(frame - 1), 0 }
          points[#points + 1] = { at(frame), 1 }
          points[#points + 1] = { at(frame + 2), 1 }
          points[#points + 1] = { at(frame + 3), 0 }
        end
        keys(comp, merge, "Blend", points)
      elseif text.from and text.from > 0 then
        keys(comp, merge, "Blend", { { at(text.from - 1), 0 }, { at(text.from), 1 } })
      end
      image = merge
    end)
  end

  out.Input = image.Output
end

for number, shot in ipairs(JOB.shots) do
  local item = items[number]
  if item then
    -- Colour page: one CDL grade per shot.
    try("colour grade", function()
      assert(item:SetCDL({ NodeIndex = "1", Slope = shot.cdl.slope, Offset = shot.cdl.offset,
        Power = shot.cdl.power, Saturation = shot.cdl.saturation }), "SetCDL was refused")
    end)
    -- Fusion page: motion, accents and typography.
    try("Fusion composition", function()
      local comp = item:AddFusionComp()
      assert(comp, "no composition")
      -- Not locked: a composition edited while locked is silently dropped by Resolve.
      assert(pcall(decorate, comp, shot))
    end)
  end
end

for _, ray in ipairs(rays_items) do
  try("light rays", function()
    assert(ray:SetProperty("CompositeMode", resolve.COMPOSITE_SCREEN), "no screen mode")
    local comp = ray:AddFusionComp()
    assert(comp, "no composition")
    local media = comp:FindTool("MediaIn1")
    local out = comp:FindTool("MediaOut1")
    local fade = comp:AddTool("BrightnessContrast", -32768, -32768)
    fade.Input = media.Output
    local base = comp:GetAttrs().COMPN_RenderStart or 0
    keys(comp, fade, "Gain", { { base, 1.0 }, { base + 3, 0.9 }, { base + 15, 0.0 } })
    out.Input = fade.Output
  end)
end

local placed = timeline:GetItemListInTrack("video", 1)
note("shots on the timeline: " .. #(placed or {}) .. " of " .. #JOB.shots)
note("timeline frames: " .. (timeline:GetEndFrame() - origin) .. " of " .. JOB.frames)
manager:SaveProject()

if JOB.render then
  try("render", function()
    resolve:OpenPage("deliver")
    project:SetCurrentRenderFormatAndCodec("mp4", "H264")
    assert(project:SetRenderSettings({ TargetDir = JOB.render.folder,
      CustomName = JOB.render.name, SelectAllFrames = true }), "render settings refused")
    local job = project:AddRenderJob()
    assert(job and job ~= "", "no render job")
    assert(project:StartRendering({ job }, false), "rendering did not start")
    note("rendering to " .. JOB.render.folder)
  end)
else
  resolve:OpenPage("edit")
end

save_report(next(problems) and "DONE WITH WARNINGS" or "DONE")
