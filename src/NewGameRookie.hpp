#pragma once

#include "extern/dtl/types.hpp"
#include "extern/dw1.hpp"

extern "C"
{
    /*
     * The new-game Rookie question: after the partner is named, Jijimon asks whether the trainer remembers their
     * Rookie and lets them pick one of the nine. Saying no keeps the vanilla quiz result (Agumon or Gabumon).
     */

    // Call when the new-game scene starts.
    void resetRookieQuestion();

    // Call every frame of the new-game scene before the vanilla newGameStateMachine. Returns true when it handled the
    // frame, in which case the vanilla state machine must not run.
    bool tickRookieQuestion();

    // The partner to start with, from PStat 0xFE: 0 or 1 from the vanilla quiz, or the type picked by the question.
    DigimonType getStarterRookie();
}
