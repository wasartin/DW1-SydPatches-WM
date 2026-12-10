#pragma once

#include "stddef.hpp"

extern "C"
{
    // Data kept in SLUS: six cup ids per day of the month and the name of each cup.
    extern const uint8_t TOURNAMENT_SCHEDULE[180];
    extern const uint8_t* TOURNAMENT_CUP_NAMES[23];

    void DGET_initTournamentSchedule();
}
