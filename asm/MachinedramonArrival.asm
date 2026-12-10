.open "work/DIGIMON/EAB_REL.BIN",0x80060000
.psx

; EAB owns all code, constants and state after the loader header. Vanilla code and data end at 0x80062054.
.org 0x80060040
.area 0x80062054-.
  .importobj "compiled/EAB.lib"

  .notice "EAB code/data space left: " + (0x80062054-.) + " bytes"
  .fill 0x80062054-.
.endarea

.close
