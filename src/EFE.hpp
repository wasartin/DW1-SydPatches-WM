#pragma once
#include "extern/stddef.hpp"

extern "C"
{
    void initializeEFE();
    uint8_t* initializeFlashData(uint8_t* arena);
    // Pops its arguments from EFE_DATA_STACK.
    void EFE_createFlash();
}
