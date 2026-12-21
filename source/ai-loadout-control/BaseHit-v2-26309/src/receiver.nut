// BH2: register once for the module, not once per vehicle. Only a complete,
// ordered packet followed by an actor-specific commit reaches the ledger.
let bh2 = { next = 0, word = 0, check = 0 }
function resetBH2() {
  bh2.next = 0
  bh2.word = 0
  bh2.check = 0
}
function bindBH2Digit(index, digit) {
  eventbus_subscribe($"WTOFFLINE_BH2_{index}_{digit}", function(...) {
    if (index == 0)
      resetBH2()
    if (index != bh2.next) {
      resetBH2()
      return
    }
    if (index < 7)
      bh2.word = bh2.word | (digit << (4 * index))
    bh2.check = bh2.check ^ digit
    bh2.next++
  })
}
for (local posBH2 = 0; posBH2 < 8; posBH2++)
  for (local nibBH2 = 0; nibBH2 < 16; nibBH2++)
    bindBH2Digit(posBH2, nibBH2)
function takeBH2(actorId) {
  local check = bh2.check
  let word = bh2.word
  let ready = bh2.next == 8
  resetBH2()
  for (local i = 0; i < 8; i++)
    check = check ^ ((actorId >> (4 * i)) & 15)
  let amount = word & 0x7ffffff
  if (!ready || check != 0 || amount <= 0 || amount > 100000000)
    return null
  return (word & 0x8000000) != 0 ? -amount / 100000000.0 : amount / 100000000.0
}
