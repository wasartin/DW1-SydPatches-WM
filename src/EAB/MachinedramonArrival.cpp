#include "../EFE.hpp"
#include "../Effects.hpp"
#include "../GameObjects.hpp"
#include "../Map.hpp"
#include "../Math.hpp"
#include "../Model.hpp"
#include "../Sound.hpp"
#include "../extern/EAB.hpp"
#include "../extern/dtl/array.hpp"
#include "../extern/dw1.hpp"
#include "../extern/libgpu.hpp"
#include "../extern/libgs.hpp"
#include "../extern/libgte.hpp"

/*
 * EAB_REL: Machinedramon's arrival at the end of the game.
 *
 * EAB_startBuildup runs first: Machinedramon (npc1) is hidden while energy rings pulse around it. EaB_tick is then
 * started by Tamer_tickMachinedramonSpawn and polled until it returns a negative frame. It flashes the screen, hides
 * the map and every other NPC, reveals Machinedramon inside a green glow with line bursts, and slowly circles the
 * camera around it before restoring everything.
 */

namespace
{
    constexpr int32_t RING_COUNT          = 3;
    constexpr int32_t BURST_COUNT         = 100;
    constexpr int32_t FLASH_COUNT         = 9;
    constexpr int32_t TOGGLED_ENTITIES    = 10;
    constexpr int32_t MACHINEDRAMON_INDEX = 2; // npc1, never hidden
    constexpr int32_t EFFECT_SOUND_VAB    = 8;

    constexpr int32_t SMALL_RING_FRAMES = 18;
    constexpr int32_t LARGE_RING_FRAMES = 9;
    constexpr int32_t BURST_FRAMES      = 86;

    constexpr int32_t REVEAL_START_FRAME   = 45;
    constexpr int32_t REVEAL_FRAME         = 50;
    constexpr int32_t FADE_END_FRAME       = 82;
    constexpr int32_t RESET_ANIM_FRAME     = 210;
    constexpr int32_t ORBIT_END_FRAME      = 290;
    constexpr int32_t CAMERA_RESTORE_FRAME = 319;
    constexpr int32_t REVEAL_END_FRAME     = 320;
    constexpr int32_t RINGS_END_FRAME      = 330;
    constexpr int32_t DONE_FRAME           = 340;

    constexpr uint32_t ANIM_IDLE   = 51;
    constexpr uint32_t ANIM_ARRIVE = 33;

    constexpr uint16_t FLASH_TPAGE = 221;
    constexpr uint16_t FLASH_CLUT  = 31168;

    enum class ArrivalState : int16_t
    {
        BUILDUP  = 0,
        REVEAL   = 1,
        COOLDOWN = 2,
    };

    struct Ring
    {
        int16_t progress; // negative when free
        Entity* entity;
    };

    struct Burst
    {
        int32_t progress; // negative when free
        SVector position;
        RGB8 color;
    };
    static_assert(sizeof(Burst) == 16);

    struct ArrivalData
    {
        int16_t frame;
        ArrivalState state;
        Entity* entity;
    };

    // Flash centers relative to the arena. The vector's padding holds each flash's maximum scale.
    constexpr dtl::array<Vector, FLASH_COUNT> FLASH_SPOTS = {{
        {0, -300, -900, 5120},
        {500, -300, -2100, 5120},
        {1000, -300, -1500, 5120},
        {600, -300, -700, 5120},
        {-800, -300, 500, 5120},
        {900, -300, -100, 5120},
        {-200, -300, -2800, 5120},
        {-1200, -300, 100, 5120},
        {-1200, -300, -2500, 5120},
    }};
    // Burst brightness over an 18 frame cycle; 0 means no burst is spawned.
    constexpr dtl::array<int8_t, 18> BURST_PATTERN = {1, 2, 3, 4, 5, 4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0};

    constexpr RGB8 BURST_BASE_COLOR = {.red = 10, .green = 255, .blue = 10};

    TMDModel* const BOSS_MODEL = reinterpret_cast<TMDModel*>(&EAB_MODEL_BUFFER);

    dtl::array<Ring, RING_COUNT> rings;
    dtl::array<Burst, BURST_COUNT> bursts;
    dtl::array<EFEFlashData, 12> flashArena;
    dtl::array<int8_t, TOGGLED_ENTITIES> hiddenEntities;
    GsRVIEW2 savedViewpoint;
    ArrivalData arrival;

    int16_t buildupFrame;
    Entity* buildupEntity;

    template<class T> void push(T value)
    {
        *reinterpret_cast<T*>(EFE_DATA_STACK) = value;
        EFE_DATA_STACK += sizeof(T);
    }

    // Recolours the flat-shaded polygons (primitive modes 0x2D and 0x2F) of the boss effect model's first object.
    void setBossModelColor(const Vector& color)
    {
        auto& object = BOSS_MODEL->objects[0];
        auto* prim   = reinterpret_cast<uint8_t*>(object.primitive_top);

        for (uint32_t i = 0; i < object.n_primitive; i++) {
            const uint8_t mode = prim[3];
            // Vanilla doesn't advance on other primitives either; the model only contains these two kinds.
            if (mode != 0x2F && mode != 0x2D) continue;

            prim[20]  = color.x;
            prim[21]  = color.y;
            prim[22]  = color.z;
            prim     += 32;
        }
    }

    void clearRings()
    {
        for (auto& ring : rings)
            ring.progress = -1;
    }

    int32_t spawnRing(Entity* entity, TickFunction tick, RenderFunction render)
    {
        for (int32_t i = 0; i < RING_COUNT; i++) {
            auto& ring = rings[i];
            if (ring.progress >= 0) continue;

            ring.progress = 0;
            ring.entity   = entity;
            return addObject(ObjectID::EAB_RING, i, tick, render);
        }
        return -1;
    }

    void tickRing(int32_t instanceId, int32_t duration)
    {
        auto& ring = rings[instanceId];
        ring.progress++;
        if (ring.progress >= duration) {
            ring.progress = -1;
            removeObject(ObjectID::EAB_RING, instanceId);
        }
    }

    void drawRing(const Ring& ring, int32_t widthStart, int32_t widthEnd, int32_t heightAmplitude, int32_t heightBase)
    {
        auto& location   = ring.entity->posData->location;
        Vector translation = {location.x, location.y, location.z, 0};
        SVector rotation   = {0, 0x800, 0, 0};
        Vector scale       = {4096, 4096, 4096, 0};

        scale.x = lerp(widthStart, widthEnd, 1, SMALL_RING_FRAMES, ring.progress);
        scale.z = scale.x;
        scale.y = sin(lerp(0, 128, 1, SMALL_RING_FRAMES, ring.progress)) * heightAmplitude / 4096 + heightBase;

        GsCOORDINATE2 coord;
        renderTMDModel(BOSS_MODEL, 0, &coord, nullptr, &translation, &rotation, &scale);
    }

    void tickSmallRing(int32_t instanceId)
    {
        tickRing(instanceId, SMALL_RING_FRAMES);
    }

    void renderSmallRing(int32_t instanceId)
    {
        drawRing(rings[instanceId], 4280, 1556, 3132, 348);
    }

    void tickLargeRing(int32_t instanceId)
    {
        tickRing(instanceId, LARGE_RING_FRAMES);
    }

    void renderLargeRing(int32_t instanceId)
    {
        drawRing(rings[instanceId], 5836, 4280, 696, 174);
    }

    int32_t spawnSmallRing(Entity* entity)
    {
        return spawnRing(entity, tickSmallRing, renderSmallRing);
    }

    int32_t spawnLargeRing(Entity* entity)
    {
        return spawnRing(entity, tickLargeRing, renderLargeRing);
    }

    void removeAllRings()
    {
        for (int32_t i = 0; i < RING_COUNT; i++) {
            if (rings[i].progress < 0) continue;

            rings[i].progress = -1;
            removeObject(ObjectID::EAB_RING, i);
        }
    }

    void tickBuildup(int32_t instanceId)
    {
        buildupFrame = (buildupFrame + 1) % 18;
        if (buildupFrame % 6 == 0) spawnSmallRing(buildupEntity);
    }

    void renderNothing(int32_t instanceId) {}

    void clearBursts()
    {
        for (auto& burst : bursts)
            burst.progress = -1;
    }

    void removeAllBursts()
    {
        for (int32_t i = 0; i < BURST_COUNT; i++) {
            if (bursts[i].progress < 0) continue;

            removeObject(ObjectID::EAB_BURST, i);
            bursts[i].progress = -1;
        }
    }

    void tickBurst(int32_t instanceId)
    {
        auto& burst = bursts[instanceId];
        if (burst.progress >= BURST_FRAMES) {
            removeObject(ObjectID::EAB_BURST, instanceId);
            burst.progress = -1;
        }
        else
            burst.progress++;
    }

    constexpr bool isDepthVisible(int32_t depth)
    {
        return depth > 32 && depth < 4096;
    }

    // Draws an expanding, fading square of lines on the ground.
    void renderBurst(int32_t instanceId)
    {
        auto& burst      = bursts[instanceId];
        const auto size  = lerp(8, 2500, 0, BURST_FRAMES, burst.progress);
        const auto& pos  = burst.position;

        dtl::array<SVector, 4> corners = {{
            {static_cast<int16_t>(pos.x + size), pos.y, static_cast<int16_t>(pos.z + size), 0},
            {static_cast<int16_t>(pos.x + size), pos.y, static_cast<int16_t>(pos.z - size), 0},
            {static_cast<int16_t>(pos.x - size), pos.y, static_cast<int16_t>(pos.z - size), 0},
            {static_cast<int16_t>(pos.x - size), pos.y, static_cast<int16_t>(pos.z + size), 0},
        }};
        dtl::array<Position, 4> screenPos;
        dtl::array<int32_t, 4> depth;

        for (int32_t i = 0; i < 4; i++) {
            const auto mapPos = getMapPosition(corners[i]);
            screenPos[i]      = {mapPos.screenX, mapPos.screenY};
            depth[i]          = mapPos.depth >> 4;
        }

        auto* prim = reinterpret_cast<LINE_F2*>(libgs_GsGetWorkBase());
        for (int32_t i = 0; i < 4; i++) {
            const auto next = (i + 1) % 4;
            if (!isDepthVisible(depth[i]) || !isDepthVisible(depth[next])) continue;

            libgpu_SetLineF2(prim);
            prim->r0 = lerp(burst.color.red, 0, 0, BURST_FRAMES, burst.progress);
            prim->g0 = lerp(burst.color.green, 0, 0, BURST_FRAMES, burst.progress);
            prim->b0 = lerp(burst.color.blue, 0, 0, BURST_FRAMES, burst.progress);
            prim->x0 = screenPos[i].x;
            prim->y0 = screenPos[i].y;
            prim->x1 = screenPos[next].x;
            prim->y1 = screenPos[next].y;
            libgpu_AddPrim(ACTIVE_ORDERING_TABLE->origin + 3999, prim);
            prim++;
        }
        libgs_GsSetWorkBase(prim);
    }

    int32_t spawnBurst(const Vector& position, const RGB8& color)
    {
        for (int32_t i = 0; i < BURST_COUNT; i++) {
            auto& burst = bursts[i];
            if (burst.progress >= 0) continue;

            burst.progress   = 0;
            burst.position.x = position.x;
            burst.position.y = position.y;
            burst.position.z = position.z;
            burst.color      = color;
            addObject(ObjectID::EAB_BURST, i, tickBurst, renderBurst);
            return i;
        }
        return -1;
    }

    // Adds a semi-transparent screen-sized quad, using the flash texture and the given colour.
    void addScreenQuad(int32_t left, int32_t top, const Vector& color, int32_t otIndex)
    {
        auto* prim = reinterpret_cast<POLY_FT4*>(libgs_GsGetWorkBase());
        libgpu_SetPolyFT4(prim);
        libgpu_SetSemiTrans(prim, 1);
        prim->tpage = FLASH_TPAGE;
        prim->clut  = FLASH_CLUT;
        prim->x0    = left;
        prim->y0    = top;
        prim->x1    = left + 320;
        prim->y1    = top;
        prim->x2    = left;
        prim->y2    = top + 240;
        prim->x3    = left + 320;
        prim->y3    = top + 240;
        prim->u0    = 0;
        prim->v0    = 128;
        prim->u1    = 3;
        prim->v1    = 128;
        prim->u2    = 0;
        prim->v2    = 131;
        prim->u3    = 3;
        prim->v3    = 131;
        prim->r0    = color.x;
        prim->g0    = color.y;
        prim->b0    = color.z;
        libgpu_AddPrim(ACTIVE_ORDERING_TABLE->origin + otIndex, prim);
        libgs_GsSetWorkBase(prim + 1);
    }

    // Close to the camera, assumes the default drawing offset.
    void renderScreenFlash(const Vector& color)
    {
        addScreenQuad(-160, -120, color, 10);
    }

    // Far from the camera, follows the current drawing offset.
    void renderScreenTint(const Vector& color)
    {
        addScreenQuad(-DRAWING_OFFSET_X, -DRAWING_OFFSET_Y, color, 4000);
    }

    // Hides every entity except Machinedramon and remembers which ones were visible, or restores them.
    void setEntitiesHidden(bool restore)
    {
        for (int32_t i = 0; i < TOGGLED_ENTITIES; i++) {
            auto* entity = ENTITY_TABLE.table[i];
            if (i == MACHINEDRAMON_INDEX) {
                if (!restore) hiddenEntities[i] = 0;
                continue;
            }
            // Vanilla dereferenced empty slots, poking low kernel memory. Skip them instead.
            if (entity == nullptr) {
                if (!restore) hiddenEntities[i] = 0;
                continue;
            }

            if (restore)
                entity->isOnMap = hiddenEntities[i];
            else if (entity->isOnMap != 0) {
                entity->isOnMap   = 0;
                hiddenEntities[i] = 1;
            }
            else
                hiddenEntities[i] = 0;
        }
    }

    // Places the camera behind the entity's root bone, rotated by rotation, distance away and height above it.
    void calculateOrbitCamera(Vector* target, Vector* eye, Entity* entity, SVector* rotation, int32_t distance,
                              int32_t height)
    {
        Matrix matrix;
        calculateBoneMatrix(entity, 0, &matrix);
        target->x = matrix.t[0];
        target->y = matrix.t[1] - 100;
        target->z = matrix.t[2];

        libgte_RotMatrixZYX(rotation, &matrix);
        Vector offset = {0, 0, distance, 0};
        libgte_ApplyMatrixLV(&matrix, &offset, eye);
        eye->x += target->x;
        eye->y += target->y - height;
        eye->z += target->z;
    }

    void spawnRevealBurst(Entity* entity)
    {
        const auto pattern = BURST_PATTERN[arrival.frame % 18];
        if (pattern == 0) return;

        auto color  = BURST_BASE_COLOR;
        color.green = lerp(50, 230, 1, 5, pattern);
        color.green = color.green * sin(lerp(0, 128, REVEAL_FRAME, ORBIT_END_FRAME, arrival.frame)) / 4096;
        spawnBurst(entity->posData->location, color);
    }

    void tickRevealCamera(Entity* entity)
    {
        SVector rotation = {0, 0, 0, 0};
        if (arrival.frame >= REVEAL_FRAME && arrival.frame <= ORBIT_END_FRAME)
            rotation.y = lerp(1820, 5916, REVEAL_FRAME, ORBIT_END_FRAME, arrival.frame);
        else
            rotation.y = 5916;
        rotation.y += entity->posData->rotation.y;

        const auto distance = lerp(3500, 3000, REVEAL_FRAME, REVEAL_END_FRAME, arrival.frame);
        const auto height   = lerp(600, 50, REVEAL_FRAME, REVEAL_END_FRAME, arrival.frame);

        Vector target;
        Vector eye;
        calculateOrbitCamera(&target, &eye, entity, &rotation, distance, height);
        GS_VIEWPOINT.refpointX   = target.x;
        GS_VIEWPOINT.refpointY   = target.y;
        GS_VIEWPOINT.refpointZ   = target.z;
        GS_VIEWPOINT.viewpointX  = eye.x;
        GS_VIEWPOINT.viewpointY  = eye.y;
        GS_VIEWPOINT.viewpointZ  = eye.z;
    }

    void startReveal(Entity* entity)
    {
        arrival.state   = ArrivalState::REVEAL;
        entity->isOnMap = 1;
        startAnimation(entity, ANIM_ARRIVE);
        setEntitiesHidden(false);
        setMapLayerEnabled(0);
        savedViewpoint = GS_VIEWPOINT;
        removeObject(ObjectID::EAB_BUILDUP, 0);
        stopSound();
        playSound2(EFFECT_SOUND_VAB, 2);
        static_cast<DigimonEntity*>(entity)->stats.vabId = 5;
    }

    void tickReveal(Entity* entity)
    {
        spawnLargeRing(entity);
        if (arrival.frame == RESET_ANIM_FRAME) startAnimation(entity, ANIM_IDLE);

        if (arrival.frame >= REVEAL_FRAME && arrival.frame <= FADE_END_FRAME) {
            const auto brightness = lerp(255, 0, REVEAL_FRAME, FADE_END_FRAME, arrival.frame);
            renderScreenFlash({brightness, brightness, brightness, 0});
        }

        spawnRevealBurst(entity);
        renderScreenTint({255, 255, 255, 0});

        if (arrival.frame >= REVEAL_FRAME && arrival.frame <= ORBIT_END_FRAME) {
            ENTITY1_WIREFRAME_TOTAL = lerp(128, 0, REVEAL_FRAME, ORBIT_END_FRAME, arrival.frame);
            ENTITY1_WIREFRAME_TOTAL = 16 - sin(ENTITY1_WIREFRAME_TOTAL) * 16 / 4096;
        }

        tickRevealCamera(entity);

        if (arrival.frame == CAMERA_RESTORE_FRAME) GS_VIEWPOINT = savedViewpoint;
        if (arrival.frame < REVEAL_END_FRAME) return;

        arrival.state = ArrivalState::COOLDOWN;
        removeAllBursts();
        setMapLayerEnabled(1);
        setEntitiesHidden(true);
        GS_VIEWPOINT = savedViewpoint;
        stopSound();
        playSound(EFFECT_SOUND_VAB, 3);
    }

    void tickArrival(int32_t instanceId)
    {
        auto* entity = arrival.entity;
        arrival.frame++;

        if (entity->animId == ANIM_IDLE && entity->animFrame == entity->frameCount) startAnimation(entity, ANIM_IDLE);

        switch (arrival.state) {
            case ArrivalState::BUILDUP:
            {
                if (arrival.frame >= REVEAL_START_FRAME) renderScreenFlash({255, 255, 255, 0});
                if (arrival.frame < REVEAL_FRAME) return;

                startReveal(entity);
                tickReveal(entity); // vanilla falls through into the first reveal frame
                return;
            }
            case ArrivalState::REVEAL:
            {
                tickReveal(entity);
                return;
            }
            case ArrivalState::COOLDOWN:
            {
                if (arrival.frame < RINGS_END_FRAME) spawnLargeRing(entity);
                if (arrival.frame < DONE_FRAME) return;

                removeAllRings();
                arrival.frame = -1;
                removeObject(ObjectID::EAB_ARRIVAL, instanceId);
                return;
            }
        }
    }

    void createArenaFlashes()
    {
        initializeFlashData(reinterpret_cast<uint8_t*>(flashArena.data()));

        for (auto& spot : FLASH_SPOTS) {
            Vector colorMax = {255, 255, 255, 0};
            Vector colorMin = {20, 20, 20, 0};

            push<int32_t>(32);                                // mode
            push<const Vector*>(&spot);                       // world position
            push<int32_t>(34);                                // fixed depth
            push<int32_t>(50);                                // duration
            push<int32_t>(0);                                 // min scale
            push<int32_t>(spot.pad);                          // max scale
            push<Vector*>(&colorMin);                         // min colour
            push<Vector*>(&colorMax);                         // max colour
            EFE_createFlash();
        }
    }
} // namespace

extern "C"
{
    void EAB_startBuildup(Entity* entity)
    {
        libgs_GsMapModelingData(reinterpret_cast<uint32_t*>(BOSS_MODEL) + 1);
        setBossModelColor({60, 60, 60, 0});

        buildupFrame  = 0;
        buildupEntity = entity;
        addObject(ObjectID::EAB_BUILDUP, 0, tickBuildup, renderNothing);
        clearRings();

        entity->isOnMap = 0;
        playSound2(EFFECT_SOUND_VAB, 0);
    }

    int32_t EaB_tick(Entity* entity, bool isInitialized)
    {
        if (isInitialized) return arrival.frame;

        arrival.frame  = 0;
        arrival.state  = ArrivalState::BUILDUP;
        arrival.entity = entity;
        addObject(ObjectID::EAB_ARRIVAL, 0, tickArrival, renderNothing);
        clearBursts();
        createArenaFlashes();
        playSound(EFFECT_SOUND_VAB, 1);
        return 0;
    }
}
