import "DataBlock" as DataBlock
from "%globalScripts/gameTypeConsts.nut" import GT_VERSUS

let chapters = {}
let missions = {}

function load() {
  if (missions.len())
    return
  foreach (row in require("%scripts/offline/custommissiondata.nut")) {
    let block = DataBlock()
    foreach (key, value in row)
      block[key] = value
    block.setBool("offlineSkirmish", true)
    block.setInt("_gameType", GT_VERSUS)
    missions[row.name] <- block
    if (row.chapter not in chapters)
      chapters[row.chapter] <- []
    chapters[row.chapter].append(block)
  }
}

return {
  chapters = function() { load(); return chapters.values() }
  byName = function(name) { load(); return missions?[name] }
}
