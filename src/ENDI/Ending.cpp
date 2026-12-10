#include "../Effects.hpp"
#include "../GameObjects.hpp"
#include "../Math.hpp"
#include "../Model.hpp"
#include "../Sound.hpp"
#include "../extern/ENDI.hpp"
#include "../extern/dtl/array.hpp"
#include "../extern/dw1.hpp"
#include "../extern/libc.hpp"
#include "../extern/libgpu.hpp"
#include "../extern/libgte.hpp"

/*
 * ENDI_REL: the ending sequence where the Tamer is sent home.
 *
 * Started by the script engine through Tamer_tickEnding, which calls ENDI_tickEnding once to set up and then polls it
 * until it returns a negative frame. The Tamer's CLUT fades to black (and therefore transparent) while their model is
 * drawn additively, 80 sparkles gather on random bones, the model swells and shrinks away, and the sparkles finally
 * fly upwards.
 */

namespace
{
    constexpr int32_t SPARKLE_COUNT      = 80;
    constexpr int32_t CLUT_PIXEL_COUNT   = 16 * 24;
    constexpr int32_t FADE_FRAMES        = 60;
    constexpr int32_t SHRINK_START_FRAME = 78;
    constexpr int32_t BURST_FRAME        = 80;
    constexpr int32_t BURST_SPEED        = -450;
    constexpr int32_t BURST_GRAVITY      = 20;
    constexpr int32_t ENDING_SOUND_VAB   = 8;

    // VRAM area holding the Tamer's CLUTs.
    constexpr RECT TAMER_CLUT_RECT = {.x = 0, .y = 488, .width = 16, .height = 24};

    enum class EndingState : int16_t
    {
        FADE_OUT = 0,
        SHRINK   = 1,
        BURST    = 2,
        DONE     = 3,
        ABORT    = 10,
    };

    struct Sparkle
    {
        int16_t isInactive; // negative when the slot is free
        int16_t boneId;
        Entity* entity;
        SVector offset;
        SVector position;
    };
    static_assert(sizeof(Sparkle) == 24);

    struct EndingData
    {
        int32_t frame;
        Entity* entity;
        EndingState state;
        int16_t burstSpeed;
    };

    dtl::array<Sparkle, SPARKLE_COUNT> sparkles;
    // While set, sparkles follow the bone they were spawned on. Afterwards they are positioned relative to burstCenter.
    bool sparklesFollowBones;
    SVector burstCenter;
    EndingData ending;

    // Packs the colour back together and marks every non-black entry as semi-transparent (STP bit).
    // Pure black stays 0x0000, i.e. fully transparent.
    uint16_t packSemiTransparent(int32_t red, int32_t green, int32_t blue)
    {
        uint16_t color = red | (green << 5) | (blue << 10);
        if (red != 0 || green != 0 || blue != 0) color |= 0x8000;
        return color;
    }

    void uploadTamerClut(uint16_t* buffer)
    {
        libgpu_LoadImage(&TAMER_CLUT_RECT, buffer);
        libgpu_DrawSync(0);
    }

    void storeTamerClut(uint16_t* buffer)
    {
        libgpu_StoreImage(&TAMER_CLUT_RECT, reinterpret_cast<uint32_t*>(buffer));
        libgpu_DrawSync(0);
    }

    void makeClutSemiTransparent(uint16_t* buffer)
    {
        for (int32_t i = 0; i < CLUT_PIXEL_COUNT; i++) {
            const auto color = buffer[i];
            buffer[i]        = packSemiTransparent(color & 0x1F, (color >> 5) & 0x1F, (color >> 10) & 0x1F);
        }
        uploadTamerClut(buffer);
    }

    // Scales every colour of source by (tMax - tCurrent) / (tMax - tMin), writes it to target and uploads it.
    void fadeClut(const uint16_t* source, uint16_t* target, int32_t tMin, int32_t tMax, int32_t tCurrent)
    {
        const int32_t remaining = tMax - tCurrent;
        const int32_t duration  = tMax - tMin;

        for (int32_t i = 0; i < CLUT_PIXEL_COUNT; i++) {
            const auto color = source[i];
            const auto red   = static_cast<int16_t>((color & 0x1F) * remaining / duration);
            const auto green = static_cast<int16_t>(((color >> 5) & 0x1F) * remaining / duration);
            const auto blue  = static_cast<int16_t>(((color >> 10) & 0x1F) * remaining / duration);
            target[i]        = packSemiTransparent(red, green, blue);
        }
        uploadTamerClut(target);
    }

    // Switches all textured Gouraud polygons of the Tamer model to additive semi-transparency.
    void makeModelAdditive(Entity* entity)
    {
        auto* model = getEntityModelComponent(static_cast<int32_t>(entity->type), EntityType::PLAYER)->modelPtr;

        for (int32_t i = 0; i < model->objectCount; i++) {
            auto& object = model->objects[i];
            auto* prim   = reinterpret_cast<uint8_t*>(object.primitive_top);

            for (uint32_t j = 0; j < object.n_primitive; j++) {
                const uint8_t code = prim[3];
                if (code != 0x34 && code != 0x36 && code != 0x3C && code != 0x3E) {
                    // Vanilla doesn't advance on unknown primitives either; the Tamer models only use these four.
                    continue;
                }

                prim[3]    = code | 0x02; // enable semi-transparency
                auto* tsb  = reinterpret_cast<uint16_t*>(prim + 10);
                *tsb       = (*tsb & ~0x60) | 0x20; // blend mode 1: additive
                prim      += (code & 0x08) ? 36 : 28; // quad : triangle
            }
        }
    }

    void clearSparkles()
    {
        for (auto& sparkle : sparkles)
            sparkle.isInactive = -1;
    }

    void spawnSparkle(Entity* entity, int16_t boneId)
    {
        for (auto& sparkle : sparkles) {
            if (sparkle.isInactive >= 0) continue;

            sparkle.isInactive = 0;
            sparkle.boneId     = boneId;
            sparkle.entity     = entity;
            sparkle.offset.x   = rand() % 140 - 70;
            sparkle.offset.y   = rand() % 80 - 40;
            sparkle.offset.z   = rand() % 80 - 40;
            return;
        }
        // Vanilla wrote past the end of the array when full. The sequence spawns exactly 80, so this never triggers.
    }

    // Transforms a sparkle's offset, scaled like the model, by a bone matrix into world space.
    SVector toBoneSpace(const Sparkle& sparkle, Matrix* boneMatrix)
    {
        const auto& scale = sparkle.entity->posData->scale;

        SVector pos;
        pos.x = sparkle.offset.x * scale.x / 4096;
        pos.y = sparkle.offset.y * scale.y / 4096;
        pos.z = sparkle.offset.z * scale.z / 4096;
        libgte_ApplyMatrixSV(boneMatrix, &pos, &pos);
        pos.x += static_cast<int16_t>(boneMatrix->t[0]);
        pos.y += static_cast<int16_t>(boneMatrix->t[1]);
        pos.z += static_cast<int16_t>(boneMatrix->t[2]);
        return pos;
    }

    // Detaches all sparkles from their bones, storing their positions relative to the Tamer's root bone.
    void detachSparkles()
    {
        sparklesFollowBones = false;

        Matrix matrix;
        calculateBoneMatrix(sparkles[0].entity, 0, &matrix);
        // Vanilla read this from the wrong offset (t[1], t[2] and stack garbage). The center cancels out when the
        // sparkles are rendered, so using the actual translation produces the same result.
        burstCenter.x = matrix.t[0];
        burstCenter.y = matrix.t[1];
        burstCenter.z = matrix.t[2];

        for (auto& sparkle : sparkles) {
            if (sparkle.isInactive < 0) continue;

            calculateBoneMatrix(sparkle.entity, sparkle.boneId, &matrix);
            auto pos         = toBoneSpace(sparkle, &matrix);
            sparkle.offset.x = pos.x - burstCenter.x;
            sparkle.offset.y = pos.y - burstCenter.y;
            sparkle.offset.z = pos.z - burstCenter.z;
        }
    }

    void tickSparkles(int32_t instanceId) {}

    void renderSparkles(int32_t instanceId)
    {
        for (auto& sparkle : sparkles) {
            if (sparkle.isInactive < 0) continue;

            if (sparklesFollowBones) {
                auto matrix      = sparkle.entity->posData[sparkle.boneId].posMatrix.work;
                sparkle.position = toBoneSpace(sparkle, &matrix);
            }
            else {
                sparkle.position.x = sparkle.offset.x + burstCenter.x;
                sparkle.position.y = sparkle.offset.y + burstCenter.y;
                sparkle.position.z = sparkle.offset.z + burstCenter.z;
            }

            RGB8 color;
            color.red   = rand() % 70 + 60;
            color.green = rand() % 70 + 60;
            color.blue  = rand() % 70 + 60;
            renderFXParticle(&sparkle.position, rand() % 15 + 15, &color);
        }
    }

    void initializeSparkles()
    {
        clearSparkles();
        sparklesFollowBones = true;
        addObject(ObjectID::ENDING_SPARKLES, 0, tickSparkles, renderSparkles);
    }

    void spawnSparkleOnRandomBone(Entity* entity)
    {
        const auto boneCount = DIGIMON_DATA[static_cast<int32_t>(entity->type)].boneCount;
        spawnSparkle(entity, ending.frame % (boneCount - 1) + 1);
    }

    void setModelScale(Entity* entity, int32_t scale)
    {
        auto& modelScale = entity->posData->scale;
        modelScale.x     = scale;
        modelScale.y     = scale;
        modelScale.z     = scale;
    }

    void tickEnding(int32_t instanceId)
    {
        auto* entity = ending.entity;
        ending.frame++;

        switch (ending.state) {
            case EndingState::FADE_OUT:
            {
                fadeClut(ENDI_BASE_CLUT_BUFFER, ENDI_FADED_CLUT_BUFFER, 0, FADE_FRAMES, ending.frame);
                spawnSparkleOnRandomBone(entity);
                if (ending.frame >= FADE_FRAMES) ending.state = EndingState::SHRINK;
                break;
            }
            case EndingState::SHRINK:
            {
                spawnSparkleOnRandomBone(entity);

                // shrink slightly, then swell up right before vanishing
                int32_t scale;
                if (ending.frame < SHRINK_START_FRAME + 1)
                    scale = lerp(4096, 2457, FADE_FRAMES, SHRINK_START_FRAME, ending.frame);
                else
                    scale = lerp(2457, 6144, SHRINK_START_FRAME, BURST_FRAME, ending.frame);
                setModelScale(entity, scale);

                if (ending.frame >= BURST_FRAME) {
                    playSound(ENDING_SOUND_VAB, 1);
                    ending.state = EndingState::BURST;
                    detachSparkles();
                    ending.burstSpeed = BURST_SPEED;
                }
                break;
            }
            case EndingState::BURST:
            {
                burstCenter.y     += ending.burstSpeed;
                ending.burstSpeed += BURST_GRAVITY;
                if (ending.burstSpeed >= 0) ending.state = EndingState::DONE;
                break;
            }
            case EndingState::DONE:
            case EndingState::ABORT:
            {
                stopSound();
                removeObject(ObjectID::ENDING_SPARKLES, 0);
                removeObject(ObjectID::ENDING, instanceId);
                ending.frame = -1;
                break;
            }
        }
    }

    void renderEnding(int32_t instanceId) {}
} // namespace

extern "C"
{
    int32_t ENDI_tickEnding(Entity* entity, bool isInitialized)
    {
        if (isInitialized) return ending.frame;

        ending.frame  = 0;
        ending.state  = EndingState::FADE_OUT;
        ending.entity = entity;

        storeTamerClut(ENDI_BASE_CLUT_BUFFER);
        makeClutSemiTransparent(ENDI_BASE_CLUT_BUFFER);
        makeModelAdditive(ENTITY_TABLE.tamer);

        PLAYER_SHADOW_ENABLED = 0;
        addObject(ObjectID::ENDING, 0, tickEnding, renderEnding);
        initializeSparkles();
        playSound(ENDING_SOUND_VAB, 0);
        return 0;
    }
}
