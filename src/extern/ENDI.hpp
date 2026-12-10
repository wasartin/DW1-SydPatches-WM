#pragma once

#include "dw1.hpp"
#include "stddef.hpp"

extern "C"
{
    // Pointers kept in SLUS data; both point into the general-purpose buffer at 0x80010000.
    extern uint16_t* ENDI_FADED_CLUT_BUFFER;
    extern uint16_t* ENDI_BASE_CLUT_BUFFER;

    int32_t ENDI_tickEnding(Entity* entity, bool isInitialized);
}
