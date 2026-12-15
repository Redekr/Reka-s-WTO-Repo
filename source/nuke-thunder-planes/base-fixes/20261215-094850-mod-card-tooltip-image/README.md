# SUPERSEDED

This folder is the early direct-GUI-replacement staging from 2026-12-15 09:48.

It was superseded by the standalone WOP patch:

`..\20261215-100613-nuclear-mod-card-images\nuclear-mod-card-images-1.0.0.woppatch`

The direct apply scripts (`apply_gui_patch.py`, `apply-gui-tooltip-fix.cmd`) and the
direct-patched GUI archive have been removed. Do not install the old direct fix:
it only added the customTooltipImage fallback and did not preserve the base
customImage, so it would leave the tree thumbnails broken with the v1.0.2 packages.

The original GUI and client-build backups are retained here for reference.
Use the standalone .woppatch with WOP-PatchLoader / wop_patch instead.
