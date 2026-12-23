// Presentation and metadata identity rules. No scores, rewards or death state.
let ammoActions = ["shell", "bullet", "bomb", "rocket", "torpedo"]
let isAmmoAction = @(action) ammoActions.contains(action)
let isParticipant = @(row) row != null && !(row?.isWorldAI ?? false)

// Exact native icon assets are type evidence for a known projectile name.
// Do not classify by projectile spelling, aircraft loadout, or generic damage.
let nativeIconActions = {
  ["!#ui/gameuiskin#ac_shell_tank.avif"] = "shell",
  ["!#ui/gameuiskin#ap_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apbc_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apc_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apcbc_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apcr_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apds_belt.avif"] = "shell",
  ["!#ui/gameuiskin#apds_tank.avif"] = "shell",
  ["!#ui/gameuiskin#apdsfs_tank.avif"] = "shell",
  ["!#ui/gameuiskin#aphe_tank.avif"] = "shell",
  ["!#ui/gameuiskin#aphebc_tank.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_black.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_black_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_blue.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_blue_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_blue_yellow.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_blue_yellow_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_brown.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_red.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_red_blue.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_red_blue_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_red_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_yellow.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_cannon_yellow_green.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_dist_fuze_cannon_yellow.avif"] = "shell",
  ["!#ui/gameuiskin#he_frag_base_fuse_tank.avif"] = "shell",
  ["!#ui/gameuiskin#he_frag_dist_fuse_ship.avif"] = "shell",
  ["!#ui/gameuiskin#he_frag_proxi_fuze_ship.avif"] = "shell",
  ["!#ui/gameuiskin#he_frag_tank.avif"] = "shell",
  ["!#ui/gameuiskin#he_grenade_tank.avif"] = "shell",
  ["!#ui/gameuiskin#heat_fs_tank.avif"] = "shell",
  ["!#ui/gameuiskin#heat_grenade_tank.avif"] = "shell",
  ["!#ui/gameuiskin#heat_tank.avif"] = "shell",
  ["!#ui/gameuiskin#hesh_tank.avif"] = "shell",
  ["!#ui/gameuiskin#practice_tank.avif"] = "shell",
  ["!#ui/gameuiskin#sap_tank.avif"] = "shell",
  ["!#ui/gameuiskin#sapbc_tank.avif"] = "shell",
  ["!#ui/gameuiskin#shrapnel_dist_fuse_tank.avif"] = "shell",
  ["!#ui/gameuiskin#shrapnel_tank.avif"] = "shell",
  ["!#ui/gameuiskin#smoke_tank.avif"] = "shell",
  ["!#ui/gameuiskin#snowball_tank.avif"] = "shell",
  ["!#ui/gameuiskin#vog_ship.avif"] = "shell",
  ["!#ui/gameuiskin#bullet_gun_black_blue.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_blue.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_blue_green.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_brown.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_green.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_red.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_red_blue.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_red_blue_green.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_red_green.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_yellow.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_yellow_green.avif"] = "bullet",
  ["!#ui/gameuiskin#bullet_gun_yellow_red.avif"] = "bullet",
  ["!#ui/gameuiskin#bomb_big_01.avif"] = "bomb",
  ["!#ui/gameuiskin#bomb_glide_little.avif"] = "bomb",
  ["!#ui/gameuiskin#bomb_jdam_01.avif"] = "bomb",
  ["!#ui/gameuiskin#bomb_little_01.avif"] = "bomb",
  ["!#ui/gameuiskin#bomb_middle_01.avif"] = "bomb",
  ["!#ui/gameuiskin#napalm_fire_bomb.avif"] = "bomb",
  ["!#ui/gameuiskin#agm_glide_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#agm_heavy_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#agm_lr_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#agm_middle_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#agm_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_longrange_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_midrange_missile"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_midrange_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_type_b_midrange_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_type_c_midrange_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#air_to_air_type_f_midrange_missile.avif"] = "rocket",
  ["!#ui/gameuiskin#atgm.avif"] = "rocket",
  ["!#ui/gameuiskin#atgm_he.avif"] = "rocket",
  ["!#ui/gameuiskin#atgm_tandem.avif"] = "rocket",
  ["!#ui/gameuiskin#atgm_vt_fuze.avif"] = "rocket",
  ["!#ui/gameuiskin#rocket.avif"] = "rocket",
  ["!#ui/gameuiskin#rocket_tank.avif"] = "rocket",
  ["!#ui/gameuiskin#sam.avif"] = "rocket",
  ["!#ui/gameuiskin#torpedo.avif"] = "torpedo",
}
function actionFromNativeIcons(icons) {
  foreach (icon in icons)
    if (icon in nativeIconActions)
      return nativeIconActions[icon]
  return ""
}

function isNativeProjectileDestruction(message, knownProjectileLabel) {
  return !(message?.offlineCombat ?? false) && (message?.isKill ?? true)
    && (message?.victimUnitName ?? "") == ""
    && message?.withVictimPlayerName == false
    && isAmmoAction(message?.action) && knownProjectileLabel
}

function shouldShow(message, nativeVictimParticipant, nativeOffenderParticipant, knownProjectileLabel) {
  if (message?.offlineCombat ?? false)
    return (message?.offlineVictimParticipant ?? false)
      || (message?.offlineVictimWorldAI ?? false)
      || ((message?.offlineOffenderParticipant ?? false) && (message?.offlineVictimGround ?? false))
  return nativeVictimParticipant || (nativeOffenderParticipant
    && isNativeProjectileDestruction(message, knownProjectileLabel))
}

function canMergeNative(snapshot, report, now) {
  if (report.victimEid != snapshot.victimEid || now - report.time < 0.0 || now - report.time >= 30.0)
    return false
  if (snapshot.offenderEid == null)
    return report.offenderEid == null && ["crash", "exit"].contains(report.data?.action)
  return report.offenderEid != null && report.offenderEid == snapshot.offenderEid
}

return {actionFromNativeIcons, isAmmoAction, isParticipant, isNativeProjectileDestruction, shouldShow, canMergeNative}
