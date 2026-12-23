from "dagor.system" import get_arg_value_by_name
from "%sqstd/json.nut" import loadJson

let root = get_arg_value_by_name("offlineProjectDir")
let definitions = root != null
  ? loadJson($"{root}/data/world-target-catalog.json", {logger = null})?.units ?? {}
  : {}

let keysLower = {}
foreach (name, _definition in definitions)
  keysLower[name.tolower()] <- name
function key(unit) {
  if (unit == null || typeof(unit) != "string")
    return null
  if (definitions?[unit] != null)
    return unit
  return keysLower?[unit.tolower()] ?? null
}
function get(unit) {
  let canonical = key(unit)
  return canonical == null ? null : definitions[canonical]
}

return {
  get
  key
  group = @(unit) get(unit)?.shopGroup,
  unitClass = @(unit) get(unit)?["class"]
}
