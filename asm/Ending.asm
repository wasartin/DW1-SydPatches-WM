.open "work/DIGIMON/ENDI_REL.BIN",0x80060000
.psx

; ENDI owns all code and state after the loader header. Vanilla code, sparkle array and state end at 0x80061534.
.org 0x80060040
.area 0x80061534-.
  .importobj "compiled/ENDI.lib"

  .notice "ENDI code/data space left: " + (0x80061534-.) + " bytes"
  .fill 0x80061534-.
.endarea

.close
