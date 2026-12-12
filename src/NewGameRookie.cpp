#include "NewGameRookie.hpp"

#include "Script.hpp"
#include "extern/dw1.hpp"
#include "generated/NewGameText.hpp"

/*
 * The vanilla intro (newGameStateMachine, not decompiled) is a state machine on SCRIPT_STATE_2:
 *   28 "Good Name." -> 30 "That's all the questions I have. See ya later!" -> 31 close and return.
 * Its textboxes set SCRIPT_STATE_2 to 1 while they wait, and the textbox code moves on to SCRIPT_NEXT_STATE_2
 * (+ the answer for a choice), see tickScriptDialogueBox in VanillaTextbox.cpp.
 *
 * The Rookie question takes over when the intro reaches state 30 the first time, runs its own states the same way,
 * then hands state 30 back to the vanilla code.
 *
 * PStat 0xFE holds the starter: the quiz writes 0 (Agumon) or 1 (Gabumon); the question writes the picked type.
 */

namespace
{
    constexpr uint32_t PSTAT_STARTER   = 0xFE;
    constexpr uint8_t QUIZ_GABUMON     = 1;
    constexpr int32_t SPEAKER_IN_TEXT  = 0xFE; // the intro writes the speaker's name into the text
    constexpr uint16_t STATE_WAIT      = 1;
    constexpr uint16_t STATE_THATS_ALL = 30;

    // Pages show two Rookies and "More...", in this order (dialogue/newgame.txt has the same order).
    constexpr DigimonType ROOKIES[] = {
        DigimonType::AGUMON,
        DigimonType::GABUMON,
        DigimonType::PATAMON,
        DigimonType::ELECMON,
        DigimonType::BIYOMON,
        DigimonType::KUNEMON,
        DigimonType::PALMON,
        DigimonType::BETAMON,
        DigimonType::PENGUINMON,
    };
    constexpr int32_t ROOKIE_COUNT = sizeof(ROOKIES) / sizeof(ROOKIES[0]);
    constexpr int32_t PER_PAGE     = 2;
    constexpr int32_t PAGE_COUNT   = (ROOKIE_COUNT + PER_PAGE - 1) / PER_PAGE;

    constexpr const uint8_t* PAGES[] = {
        NewGameText::page0,
        NewGameText::page1,
        NewGameText::page2,
        NewGameText::page3,
        NewGameText::page4,
    };
    static_assert(sizeof(PAGES) / sizeof(PAGES[0]) == PAGE_COUNT, "one page text per page");

    enum State : uint16_t
    {
        ASK            = 40,
        ASK_CHOICE     = 41,
        REMEMBERS      = 42, // ASK_CHOICE + Yes
        FORGOT         = 43, // ASK_CHOICE + No
        FINISH         = 49,
        PAGE           = 50, // + page: show that page
        PICK           = 60, // + page * (PER_PAGE + 1) + answer
        PICK_END       = PICK + PAGE_COUNT * (PER_PAGE + 1),
        CONFIRM_CHOICE = 80,
        CONFIRMED      = 81, // CONFIRM_CHOICE + Yes
        REJECTED       = 82, // CONFIRM_CHOICE + No
    };

    bool asked;
    bool active;
    uint8_t quizStarter;

    void say(const uint8_t* text, uint16_t next)
    {
        showTextboxText(text, SPEAKER_IN_TEXT, 0);
        SCRIPT_STATE_2      = STATE_WAIT;
        SCRIPT_NEXT_STATE_2 = next;
        SCRIPT_TEXTBOX_MODE = ScriptTextboxMode::CONFIRM;
    }

    void ask(const uint8_t* text, int32_t answers, uint16_t next)
    {
        uint32_t usePreviousSelection = 0;
        showSelectionText(text, SPEAKER_IN_TEXT, answers, &usePreviousSelection);
        SCRIPT_STATE_2      = STATE_WAIT;
        SCRIPT_NEXT_STATE_2 = next;
        SCRIPT_TEXTBOX_MODE = ScriptTextboxMode::SELECTION;
    }

    int32_t rookiesOnPage(int32_t page)
    {
        auto left = ROOKIE_COUNT - page * PER_PAGE;
        return left < PER_PAGE ? left : PER_PAGE;
    }

    void showPage(int32_t page)
    {
        ask(PAGES[page], rookiesOnPage(page) + 1, PICK + page * (PER_PAGE + 1));
    }

    void pick(int32_t page, int32_t answer)
    {
        if (answer >= rookiesOnPage(page)) { // More...
            showPage((page + 1) % PAGE_COUNT);
            return;
        }

        writePStat(PSTAT_STARTER, static_cast<uint8_t>(ROOKIES[page * PER_PAGE + answer]));
        say(NewGameText::confirm, CONFIRM_CHOICE);
    }

    void step()
    {
        const auto state = SCRIPT_STATE_2;
        if (state >= PICK && state < PICK_END) {
            pick((state - PICK) / (PER_PAGE + 1), (state - PICK) % (PER_PAGE + 1));
            return;
        }

        switch (state) {
            case ASK: say(NewGameText::remember, ASK_CHOICE); break;
            case ASK_CHOICE: ask(NewGameText::rememberChoice, 2, REMEMBERS); break;
            case REMEMBERS: say(NewGameText::which, PAGE); break;
            case FORGOT: say(NewGameText::forgot, FINISH); break;
            case PAGE: showPage(0); break;
            case CONFIRM_CHOICE: ask(NewGameText::confirmChoice, 2, CONFIRMED); break;
            case CONFIRMED: SCRIPT_STATE_2 = FINISH; break;
            case REJECTED:
                writePStat(PSTAT_STARTER, quizStarter);
                showPage(0);
                break;
            case FINISH:
                active         = false;
                SCRIPT_STATE_2 = STATE_THATS_ALL;
                break;
            default: break; // STATE_WAIT: the textbox is open
        }
    }
} // namespace

extern "C"
{
    void resetRookieQuestion()
    {
        asked  = false;
        active = false;
    }

    bool tickRookieQuestion()
    {
        if (!active) {
            if (asked || SCRIPT_STATE_2 != STATE_THATS_ALL) return false;
            asked          = true;
            active         = true;
            quizStarter    = readPStat(PSTAT_STARTER);
            SCRIPT_STATE_2 = ASK;
        }

        step();
        return true;
    }

    DigimonType getStarterRookie()
    {
        const auto starter = readPStat(PSTAT_STARTER);
        if (starter == QUIZ_GABUMON) return DigimonType::GABUMON;
        for (auto rookie : ROOKIES)
            if (starter == static_cast<uint8_t>(rookie)) return rookie;
        return DigimonType::AGUMON;
    }
}
