.open "work/DIGIMON/DGET_REL.BIN",0x80080800
.psx

; DGET owns all code, constants and state after the loader header. Vanilla code and data end at 0x80081cf8.
.org 0x80080840
.area 0x80081cf8-.
  .importobj "compiled/DGET.lib"

  .notice "DGET code/data space left: " + (0x80081cf8-.) + " bytes"
  .fill 0x80081cf8-.
.endarea

.close
