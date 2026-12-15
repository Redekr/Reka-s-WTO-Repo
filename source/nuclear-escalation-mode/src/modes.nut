let groups = {army = "陆战", aviation = "空战", fleet = "海战"}
let items = []
foreach (difficulty in ["arcade", "realistic"])
  foreach (group in ["aviation", "army", "fleet"])
    items.append({id = $"offline_{group}_{difficulty}", group, difficulty,
      text = $"{groups[group]} · {difficulty == "arcade" ? "街机娱乐" : "历史性能"}"})

foreach (group in ["aviation", "army"])
  items.append({id = $"offline_{group}_defense", group, difficulty = "arcade", defense = true,
    text = $"{groups[group]} · 守卫模式（街机）"})

function current(profile) {
  let selected = items.findvalue(@(mode) mode.id == profile?.options.modeId)
  if (selected != null)
    return selected
  let group = profile?.group == "helicopters" ? "army" : profile?.group ?? "army"
  let difficulty = profile?.group == "helicopters" ? "realistic" : profile?.options.difficulty ?? "arcade"
  return items.findvalue(@(mode) mode.group == group && mode.difficulty == difficulty) ?? items[1]
}
return {items, current}
