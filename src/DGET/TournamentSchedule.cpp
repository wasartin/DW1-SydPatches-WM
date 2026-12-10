#include "../Font.hpp"
#include "../Input.hpp"
#include "../ItemMenu.hpp"
#include "../Script.hpp"
#include "../Sound.hpp"
#include "../Tournament.hpp"
#include "../UIElements.hpp"
#include "../VanillaText.hpp"
#include "../VanillaTextbox.hpp"
#include "../extern/DGET.hpp"
#include "../extern/dtl/array.hpp"
#include "../extern/dw1.hpp"
#include "../extern/libc.hpp"
#include "../extern/libgpu.hpp"

/*
 * DGET_REL: the arena's tournament schedule and registration.
 *
 * The overlay is loaded with the arena maps and ticked by script instruction 0x64 while SCRIPT_STATE_2 drives the
 * state machine below. It shows the cups of the next five days, lets the player inspect them and register for one
 * that is held today or tomorrow.
 */

namespace
{
    constexpr int32_t DAY_COUNT       = 5;
    constexpr int32_t ROW_COUNT       = 6;
    constexpr int32_t DAYS_PER_MONTH  = 30;
    constexpr int32_t REGISTER_DAYS   = 2;   // today and tomorrow
    constexpr int32_t REGISTER_CUTOFF = 600; // 10:00, the last minute for registering for today

    constexpr int32_t HEADER_BOX   = 1;
    constexpr int32_t SCHEDULE_BOX = 2;
    constexpr int32_t INFO_BOX     = 3;

    // Text lines in VRAM and in the textbox line buffer.
    constexpr int32_t HEADER_LINE       = 8;
    constexpr int32_t DAY_LINE          = 9;
    constexpr int32_t SCHEDULE_LINE     = 10;
    constexpr int32_t INFO_LINE_COUNT   = 7;
    constexpr int32_t BYTES_PER_LINE    = 64;
    constexpr int32_t LINE_HEIGHT       = 12;
    constexpr int32_t TEXT_VRAM_X       = 704;
    constexpr int32_t TEXT_VRAM_Y       = 256;
    constexpr int32_t TEXT_VRAM_X_RIGHT = 731;

    constexpr int32_t CELL_WIDTH  = 51;
    constexpr int32_t CELL_HEIGHT = 16;

    constexpr uint8_t BOX_FLAGS_SPEAKER = 0xE1;
    constexpr uint8_t BOX_FLAGS_CELL    = 0xC1;

    constexpr uint8_t NO_CUP        = 0xFF;
    constexpr uint8_t LIST_END      = 0xFE; // list entries at or above this terminate it
    constexpr uint8_t CUP_ID_MASK   = 0x3F;
    constexpr uint8_t CUP_PREFERRED = 0x40; // partner is in the cup's second list
    constexpr uint8_t CUP_ENTERABLE = 0x80; // partner is allowed to participate
    constexpr uint8_t TOMORROW_FLAG = 0x80;

    constexpr int32_t CUP_SECTION           = 10;
    constexpr int32_t ALTERNATIVE_SECTION   = 11;
    constexpr int32_t DIALOGUE_SECTION      = 1240;
    constexpr int32_t RAISED_TRIGGERS_START = 200;
    constexpr int32_t RAISED_TRIGGERS_END   = 312;

    constexpr int32_t TRIGGER_REQUIREMENT   = 18;
    constexpr int32_t TRIGGER_REGISTERED    = 37;
    constexpr int32_t TRIGGER_REMINDER      = 38;
    constexpr int32_t TRIGGER_LATE_REMINDER = 39;
    constexpr int32_t TRIGGER_PREFERRED     = 40;

    constexpr int32_t PSTAT_TOURNAMENT_DAY  = 2;
    constexpr int32_t PSTAT_TOURNAMENT_ID   = 3;
    constexpr int32_t PSTAT_REGISTERED_TYPE = 4;
    constexpr int32_t PSTAT_SPEAKER         = 254;

    enum CupEntry : int32_t
    {
        ENTRY_DESCRIPTION  = 0,
        ENTRY_REQUIREMENTS = 1,
        ENTRY_PREFERRED    = 2,
        ENTRY_ENTERABLE    = 3,
        ENTRY_OPPONENTS    = 4,
    };

    enum ScheduleState : uint16_t
    {
        STATE_OPEN     = 0,
        STATE_FINISH   = 1,
        STATE_WAIT     = 2,
        STATE_SELECTED = 3,
        STATE_CONFIRM  = 4,
        STATE_REGISTER = 5, // selected "yes"
        STATE_CANCEL   = 6, // selected "no"
    };

    // Vanilla kept this on the script array heap.
    dtl::array<uint8_t, DAY_COUNT * ROW_COUNT> schedule;
    uint8_t selectedDay;
    uint8_t selectedRow;
    bool isRegistering;

    uint8_t getSelectedCup()
    {
        return schedule[selectedDay * ROW_COUNT + selectedRow];
    }

    uint8_t* getCupList(uint8_t cup, CupEntry entry)
    {
        return getCupDataJumpTableEntry(getCupDataJumpTable(CUP_SECTION, cup), entry) + 2;
    }

    bool isPartnerInList(uint8_t cup, CupEntry entry)
    {
        const auto partnerType = static_cast<uint8_t>(PARTNER_ENTITY.type);

        for (auto* list = getCupList(cup, entry); *list < LIST_END; list++)
            if (*list == partnerType) return true;

        return false;
    }

    bool hasRaised(int32_t type)
    {
        return isTriggerSet(RAISED_TRIGGERS_START + type);
    }

    uint8_t countRaised(const uint8_t* list)
    {
        uint8_t count = 0;
        for (; *list < LIST_END; list++)
            if (hasRaised(*list)) count++;

        return count;
    }

    // Checks whether enough of the required Digimon have been raised for the cup to be held.
    bool isCupAvailable(uint8_t cup)
    {
        const auto* requirements = getCupList(cup, ENTRY_REQUIREMENTS);
        const auto* opponents    = getCupList(cup, ENTRY_OPPONENTS);
        const auto raisedCount   = requirements[0];
        const auto secondCount   = requirements[1];
        const auto type          = requirements[2];

        if (raisedCount == 0) return true;

        uint8_t count = 0;
        if (*opponents < LIST_END)
            count = countRaised(opponents);
        else {
            for (int32_t i = RAISED_TRIGGERS_START; i < RAISED_TRIGGERS_END; i++)
                if (isTriggerSet(i)) count++;
        }
        if (count < raisedCount) return false;

        switch (type) {
            case 0: return true;
            case 1: return isTriggerSet(TRIGGER_REQUIREMENT);
            case 2:
            {
                const auto* section = getScriptSection(getScript(ACTIVE_MAP_SCRIPT), ALTERNATIVE_SECTION);
                return countRaised(section + 2) >= secondCount;
            }
            default:
            {
                // vanilla compares against the type here instead of the list terminator
                count = 0;
                for (; *opponents <= type; opponents++)
                    if (hasRaised(*opponents)) count++;

                return count >= secondCount;
            }
        }
    }

    void loadSchedule()
    {
        for (int32_t i = 0; i < DAY_COUNT; i++) {
            const auto* source = TOURNAMENT_SCHEDULE + (DAY + i) % DAYS_PER_MONTH * ROW_COUNT;
            auto* out          = &schedule[i * ROW_COUNT];

            for (int32_t j = 0; j < ROW_COUNT && source[j] != NO_CUP; j++)
                if (isCupAvailable(source[j])) *out++ = source[j];
        }

        for (int32_t i = minutesOfDay() <= REGISTER_CUTOFF ? 0 : 1; i < REGISTER_DAYS; i++) {
            auto* cups = &schedule[i * ROW_COUNT];

            for (int32_t j = 0; j < ROW_COUNT && cups[j] != NO_CUP; j++) {
                const auto cup = cups[j];
                if (isPartnerInList(cup, ENTRY_ENTERABLE)) cups[j] |= CUP_ENTERABLE;
                if (isPartnerInList(cup, ENTRY_PREFERRED)) cups[j] |= CUP_PREFERRED;
            }
        }
    }

    uint8_t* writeColor(uint8_t* out, uint8_t color)
    {
        *out++ = 1;
        *out++ = color;
        return out;
    }

    uint8_t* writeSpace(uint8_t* out)
    {
        *out++ = 0x81;
        *out++ = 0x40;
        return out;
    }

    uint8_t* writeMargin(uint8_t* out)
    {
        *out++ = 0x0F;
        *out++ = 0x00;
        return out;
    }

    uint8_t* writeCup(uint8_t* out, uint8_t cup)
    {
        if (cup == NO_CUP) return writeSpace(writeColor(out, 1));

        if ((cup & (CUP_ENTERABLE | CUP_PREFERRED)) == 0)
            out = writeColor(out, 3);
        else if ((cup & CUP_PREFERRED) != 0)
            out = writeColor(out, 7);
        else
            out = writeColor(out, 1);

        const auto* name  = TOURNAMENT_CUP_NAMES[cup & CUP_ID_MASK];
        const auto length = strlen(name);

        // centers names consisting of a single double-byte character
        if (length == 2) out = writeMargin(out);
        strcpy(out, name);
        out += length;
        if (length == 2) out = writeMargin(out);

        return out;
    }

    void renderHeader(int32_t instanceId)
    {
        const auto& pos = UI_BOX_DATA[HEADER_BOX].finalPos;
        const auto uvY  = TEXTBOX_DATA[HEADER_BOX].lineOffset * LINE_HEIGHT;

#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
        // not ported yet, drawStringNew would change the looks
        drawString("Tournament", 0, uvY);
#pragma GCC diagnostic pop
        renderStringNew(0, pos.x + 6, pos.y + 3, 84, LINE_HEIGHT, TEXT_VRAM_X, TEXT_VRAM_Y + uvY, 5, 1);
    }

    void openHeader()
    {
        constexpr RECT pos{.x = -54, .y = -98, .width = 108, .height = 20};
        RECT origin{};
        setupBoxOrigin(readPStat(PSTAT_SPEAKER), &origin);
        createTextbox(HEADER_BOX, BOX_FLAGS_SPEAKER, &pos, &origin, nullptr, renderHeader);
        registerTextbox(HEADER_BOX, HEADER_LINE, 2, false, VRAMMode::FRONT_FULL);
        showMapheadTextbox(1, 0xFF, HEADER_BOX, DIALOGUE_SECTION);

        TEXTBOX_LINES_PTR[HEADER_LINE * BYTES_PER_LINE + 16] = 0x0D;

        auto* out = writeColor(TEXTBOX_LINES_PTR + DAY_LINE * BYTES_PER_LINE, 1);
        for (int32_t i = 0; i < DAY_COUNT; i++) {
            const auto day = (DAY + i) % DAYS_PER_MONTH + 1;
            out            = intToStringSJIS(out, day, 2, false);
            if (i == 0 && day < 10) out = writeSpace(out);
        }
        terminateString(out, true);
    }

    void openInfo(bool registering);

    void selectCup()
    {
        const auto cup = getSelectedCup();
        if (cup == NO_CUP || (cup & (CUP_ENTERABLE | CUP_PREFERRED)) == 0) {
            playSound(0, 11);
            return;
        }

        writePStat(PSTAT_TOURNAMENT_ID, cup & CUP_ID_MASK);
        SCRIPT_STATE_2 = STATE_SELECTED;
        playSound(0, 3);
    }

    void inspectCup()
    {
        if (getSelectedCup() == NO_CUP) {
            playSound(0, 11);
            return;
        }

        openInfo(false);
        playSound(0, 3);
    }

    void moveCursor(uint8_t& cursor, int32_t step, int32_t count)
    {
        if (step < 0)
            cursor = cursor == 0 ? count - 1 : cursor - 1;
        else
            cursor = cursor == count - 1 ? 0 : cursor + 1;

        playSound(0, 2);
    }

    void tickSchedule(int32_t instanceId)
    {
        if (UI_BOX_DATA[INFO_BOX].state != 0) return;
        if (UI_BOX_DATA[SCHEDULE_BOX].state != 1) return;
        if (!isXPressedAfterDialogue()) return;

        if (isKeyDown(InputButtons::BUTTON_TRIANGLE)) {
            SCRIPT_STATE_2 = STATE_SELECTED;
            playSound(0, 4);
        }
        else if (isKeyDown(InputButtons::BUTTON_CROSS))
            selectCup();
        else if (isKeyDown(InputButtons::BUTTON_LEFT))
            moveCursor(selectedDay, -1, DAY_COUNT);
        else if (isKeyDown(InputButtons::BUTTON_RIGHT))
            moveCursor(selectedDay, 1, DAY_COUNT);
        else if (isKeyDown(InputButtons::BUTTON_UP))
            moveCursor(selectedRow, -1, ROW_COUNT);
        else if (isKeyDown(InputButtons::BUTTON_DOWN))
            moveCursor(selectedRow, 1, ROW_COUNT);
        else if (isKeyDown(InputButtons::BUTTON_START))
            inspectCup();
    }

    RECT getCursorRect()
    {
        const auto& pos = UI_BOX_DATA[SCHEDULE_BOX].finalPos;
        return {
            .x      = static_cast<int16_t>(pos.x + 7 + selectedDay * CELL_WIDTH),
            .y      = static_cast<int16_t>(pos.y + 25 + selectedRow * CELL_HEIGHT),
            .width  = 42,
            .height = 13,
        };
    }

    void renderSchedule(int32_t instanceId)
    {
        const auto& pos = UI_BOX_DATA[SCHEDULE_BOX].finalPos;

        for (int32_t i = 0; i < DAY_COUNT; i++) {
            const auto x = 52 + i * CELL_WIDTH;
            renderVerticalLine(SCHEDULE_BOX, x, 2, 19);
            renderVerticalLine(SCHEDULE_BOX, x, 22, 100);
        }
        renderHorizontalLine(SCHEDULE_BOX, 3, 20, 254);

        const auto cursor = getCursorRect();
        renderSelectionCursor(cursor.x, cursor.y, cursor.width, cursor.height, 4);

        // day numbers, two glyphs each
        for (int32_t i = 0; i < DAY_COUNT; i++)
            renderStringNew(0,
                            pos.x + 16 + i * CELL_WIDTH,
                            pos.y + 5,
                            16,
                            LINE_HEIGHT,
                            TEXT_VRAM_X + i * 4,
                            TEXT_VRAM_Y + DAY_LINE * LINE_HEIGHT,
                            4,
                            1);

        // cup names, one glyph each
        for (int32_t row = 0; row < ROW_COUNT; row++)
            for (int32_t day = 0; day < DAY_COUNT; day++)
                renderStringNew(0,
                                pos.x + 24 + day * CELL_WIDTH,
                                pos.y + 27 + row * CELL_HEIGHT,
                                LINE_HEIGHT,
                                LINE_HEIGHT,
                                TEXT_VRAM_X + day * 3,
                                TEXT_VRAM_Y + (SCHEDULE_LINE + row) * LINE_HEIGHT,
                                4,
                                1);
    }

    void openSchedule()
    {
        selectedRow = 0;
        selectedDay = 0;

        constexpr RECT pos{.x = -130, .y = -62, .width = 260, .height = 124};
        RECT origin{};
        setupBoxOrigin(readPStat(PSTAT_SPEAKER), &origin);
        createTextbox(SCHEDULE_BOX, BOX_FLAGS_SPEAKER, &pos, &origin, tickSchedule, renderSchedule);
        registerTextbox(SCHEDULE_BOX, SCHEDULE_LINE, ROW_COUNT, false, VRAMMode::FRONT_HALF);

        for (int32_t row = 0; row < ROW_COUNT; row++) {
            auto* out = TEXTBOX_LINES_PTR + (SCHEDULE_LINE + row) * BYTES_PER_LINE;
            for (int32_t day = 0; day < DAY_COUNT; day++)
                out = writeCup(out, schedule[day * ROW_COUNT + row]);
            terminateString(out, row == ROW_COUNT - 1);
        }

        TEXTBOX_DATA[SCHEDULE_BOX].pageReady = 1;
        TEXTBOX_DATA[SCHEDULE_BOX].writeCount++;
    }

    void tickInfo(int32_t instanceId)
    {
        if (isRegistering) return;
        if (UI_BOX_DATA[INFO_BOX].state != 1) return;
        if (!isXPressedAfterDialogue()) return;
        if (!isKeyDown(InputButtons::BUTTON_CROSS | InputButtons::BUTTON_TRIANGLE | InputButtons::BUTTON_START)) return;

        triggerBoxCloseFlag(INFO_BOX);
        playSound(0, 3);
    }

    void renderInfo(int32_t instanceId)
    {
        const auto& pos = UI_BOX_DATA[INFO_BOX].finalPos;
        const auto uvY  = TEXT_VRAM_Y + TEXTBOX_DATA[INFO_BOX].lineOffset * LINE_HEIGHT;

        for (int32_t i = 0; i < INFO_LINE_COUNT; i++)
            renderStringNew(0,
                            pos.x + 6,
                            pos.y + 3 + i * 13,
                            240,
                            LINE_HEIGHT,
                            TEXT_VRAM_X,
                            uvY + i * LINE_HEIGHT,
                            3,
                            1);
    }

    // Shows the selected cup's description, either opening from its cell or above the registration dialogue.
    void openInfo(bool registering)
    {
        isRegistering = registering;

        RECT pos{.x = -126, .y = -49, .width = 252, .height = 99};
        RECT origin{};
        uint8_t flags      = BOX_FLAGS_CELL;
        int32_t lineOffset = 0;

        if (registering) {
            setupBoxOrigin(readPStat(PSTAT_SPEAKER), &origin);
            pos.y      = -79;
            flags      = BOX_FLAGS_SPEAKER;
            lineOffset = 8;
        }
        else
            origin = getCursorRect();

        createTextbox(INFO_BOX, flags, &pos, &origin, tickInfo, renderInfo);
        registerTextbox(INFO_BOX, lineOffset, INFO_LINE_COUNT, false, VRAMMode::FRONT_FULL);

        auto* backup   = SCRIPT_POINTER;
        SCRIPT_POINTER = getCupList(getSelectedCup() & CUP_ID_MASK, ENTRY_DESCRIPTION);
        showTextboxReady(INFO_BOX, 0xFF);
        ACTIVE_INSTRUCTION = 100;
        SCRIPT_POINTER     = backup;
    }

    void startSchedule()
    {
        if (isTriggerSet(TRIGGER_REGISTERED)) {
            ACTIVE_INSTRUCTION = 0;
            return;
        }

        for (auto& cup : schedule)
            cup = NO_CUP;

        writePStat(PSTAT_TOURNAMENT_ID, NO_CUP);
        loadSchedule();
        triggerBoxCloseFlag(0);
        setInputRepeatMask(BUTTON_UP | BUTTON_RIGHT | BUTTON_DOWN | BUTTON_LEFT);
        openHeader();
        openSchedule();
        SCRIPT_STATE_2 = STATE_WAIT;
    }

    void handleSelection()
    {
        setInputRepeatMask(0);
        triggerBoxCloseFlag(SCHEDULE_BOX);
        triggerBoxCloseFlag(HEADER_BOX);

        const auto cup = readPStat(PSTAT_TOURNAMENT_ID);
        if (cup == NO_CUP) {
            SCRIPT_STATE_2 = STATE_FINISH;
            return;
        }

        openInfo(true);
        if (isPartnerInList(cup, ENTRY_PREFERRED)) {
            showMapheadTextbox(3, readPStat(PSTAT_SPEAKER), 0, DIALOGUE_SECTION);
            setTrigger(TRIGGER_PREFERRED);
        }
        else {
            showMapheadTextbox(2, readPStat(PSTAT_SPEAKER), 0, DIALOGUE_SECTION);
            unsetTrigger(TRIGGER_PREFERRED);
        }

        SCRIPT_STATE_2      = STATE_WAIT;
        SCRIPT_NEXT_STATE_2 = STATE_CONFIRM;
        SCRIPT_TEXTBOX_MODE = ScriptTextboxMode::CONFIRM;
    }

    void askConfirmation()
    {
        uint32_t usePreviousSelection = 0;
        showMapheadSelection(4, 0xFD, 2, &usePreviousSelection, DIALOGUE_SECTION);
        SCRIPT_STATE_2      = STATE_WAIT;
        SCRIPT_NEXT_STATE_2 = STATE_REGISTER;
        SCRIPT_TEXTBOX_MODE = ScriptTextboxMode::SELECTION;
    }

    void registerForCup()
    {
        triggerBoxCloseFlag(INFO_BOX);
        setTrigger(TRIGGER_REGISTERED);
        setTrigger(TRIGGER_REMINDER);
        setTrigger(TRIGGER_LATE_REMINDER);

        uint8_t day = DAY;
        if (selectedDay != 0) day = (day + 1) | TOMORROW_FLAG;

        writePStat(PSTAT_TOURNAMENT_DAY, day);
        writePStat(PSTAT_REGISTERED_TYPE, static_cast<uint8_t>(PARTNER_ENTITY.type));
        SCRIPT_STATE_2 = STATE_FINISH;
    }
} // namespace

extern "C"
{
    void DGET_initTournamentSchedule()
    {
        switch (SCRIPT_STATE_2) {
            case STATE_OPEN: startSchedule(); break;
            case STATE_FINISH: ACTIVE_INSTRUCTION = 0; break;
            case STATE_WAIT: break;
            case STATE_SELECTED: handleSelection(); break;
            case STATE_CONFIRM: askConfirmation(); break;
            case STATE_REGISTER: registerForCup(); break;
            case STATE_CANCEL:
                triggerBoxCloseFlag(INFO_BOX);
                SCRIPT_STATE_2 = STATE_FINISH;
                break;
        }
    }
}
