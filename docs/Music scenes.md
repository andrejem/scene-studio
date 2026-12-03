# Music scenes

A music scene lets your lights take the colors of the **album cover** that is playing on a speaker.
A new cover means new colors. When the music stops, the lights go back to how they were before.

<img src="../img/music-editor.png" width="320" alt="A music scene in the scene editor">

## In short

- **Music** is a preset in the category *Basics*. A saved scene with this preset is a music scene.
  There is nothing else to switch on.
- The colors come from the cover that is playing on the speaker of the scene's room (a Sonos if
  there is one). You can also choose another speaker.
- The lights get the **hues** of the cover, but **vivid**: a muted or pastel cover still
  gives strong colors on the lamps (at least 80 % saturation). **Color intensity** in the scene
  editor makes them paler or even stronger ([Saved scenes](Saved%20scenes.md#color-intensity)).
  If a dark album makes the room too dark, **Deep colors** gives deep colors more brightness or
  lightens them ([Saved scenes](Saved%20scenes.md#deep-colors)).
- You decide **which colors count** – the most vivid ones or the largest areas of the cover – and
  which lights show the **main color** and which the **accents**
  ([Which colors the lights get](#which-colors-the-lights-get)).
- With the speaker *Any speaker that is playing* the scene uses the music of every room: in "any"
  mode all Sonos speakers count (without Sonos: all media players), but only while they play music
  with a cover – TV sound or line-in on a Sonos is ignored.
- **No music, no change.** As long as no cover is known, the lights stay as they are.
- When the music stops (or moves on to another room), the lights return to their state before the
  music scene after 30 seconds. If they were off, they turn off.
- A music scene can also **start by itself** when music starts, for example when the music follows
  you into another room.

## Create a music scene

1. Open **Scene Studio** → **Scenes** → **New scene** in the room you want.
2. Under **Preset**, tap **Change** and choose **Music** (category *Basics*).
3. Choose the lights under **Apply to**, usually the room.
4. In the section **Music**, check the settings:
   - **Speaker**: *Automatic* uses the speaker in the scene's room. Choose one if the room has
     several or if the speaker is in another room. *Any speaker that is playing* takes the cover of
     whichever speaker plays – music in the kitchen colors the office too (see below).
   - **Start by itself when music starts**: *Never*, *Follow* or *Always* (see below).
   - **Also when a light is already on**: only shown for *Follow* and *Always*.
   - **Continue when the lights come back on**: off by default (see *What happens when*).
   - **Keep the lights on when the music stops**: off by default. Turn it on if the music scene is
     your normal light: a pause for a phone call then leaves the light on.
   - **Colors from the cover**: which colors count, see *Which colors the lights get*.
5. **Once** or **Dynamic**, brightness and the lights of the scene work as in any other scene. With
   **Dynamic** the cover colors drift slowly between the lights, which looks best with music.
6. **Save**.

The scene gets a *Music* badge in the panel and a note symbol on the room card. It is a normal
`scene.*` entity: dashboards, automations, voice assistants and [lamp modes](Lamp%20modes.md) work
as for every scene.

## Which colors the lights get

Scene Studio takes up to five colors from the cover. The first one is the **main color**, the others
are **accents**. Two settings decide what your lights show; if you touch neither, everything works
as before.

### Colors from the cover: largest areas or most vivid

The slider in the music settings of the scene decides which color is the main color.

| Slider | Main color | Example: a portrait with red glasses in front of a pale blue sky |
|---|---|---|
| **Most vivid** (default) | The most colorful color wins, also a small one. Pale areas are ignored | Red |
| **Largest areas** | The color that fills most of the cover wins, also a pale one. It stays closer to the cover (a light sky stays light blue instead of deep blue) | Light blue, red as accent |
| in between | Both count: a color that is large and reasonably colorful wins | Light blue or red, depending on the cover |

Accent colors are always vivid. Black and dark parts of a cover never count as a color.

### Covers without colors

| Cover | Lights |
|---|---|
| White or bright without colors (also with black text or a tiny logo) | White |
| Black or dark without colors | White, dimmed to 40 % of the brightness of the scene. The next cover with colors makes the lights bright again |
| Mostly white with some color, slider towards **Largest areas** | White is the main color, the colors are accents. With **Most vivid** the colors win as before |

Before 3.6 the lights kept the colors of the cover before. That still happens only when a cover
cannot be read at all.

### Main and accent lights

In the section **Light details**, the mask of every light has **Role with music**:

- **Main**: the light shows only the main color (with two close variants, so a dynamic scene still
  moves gently). Good for the ceiling and large lights that set the mood.
- **Accent**: the light shows only the accent colors. Good for a strip, a lamp in the corner or the
  light behind the TV.
- **No role** (default): the light gets all colors of the cover, mixed, as before.

A cover with a single color has no real accent: accent lights then get a color a bit next to the
main color. Gradient lamps (Hue Signe, Play gradient …) keep showing all colors as a gradient,
starting with the color of their role. A role given to a group applies to its lights.

### Effects by cover color

Lights with effects of their own (Nanoleaf, Govee, WLED …) or with
[WLED presets](Lights%20of%20a%20scene.md#wled-presets) can react to the color of the cover: fire
for red and orange covers, an ocean effect for blue ones. The section **Effects by cover color**
lists these lights; tap one to set its rules.

<img src="../img/music-cover-rules.png" width="320" alt="Rules of a light: effect or preset for cover colors">

- A **rule** is an effect or a WLED preset and the cover colors it is for. A light can have several
  rules; each color belongs to one rule per light at most.
- The colors of a cover are sorted into ten groups: red, orange, yellow, green, turquoise, blue,
  purple, pink, white (covers without color) and dark (dark covers without color).
- Every light checks **the cover color it stands for**: a main light the main color, an accent
  light an accent color, lights without a role the colors of the cover one after the other. So one
  cover can give fire on one lamp and an ocean on the other.
- If the color has a rule, the light shows the effect or preset and leaves the color changes of the
  scene meanwhile. If not, it shows the cover colors as before. WLED effects are drawn in the cover
  color.
- A color close to the border of two groups stays in the group of the last cover, so two covers in
  almost the same orange do not switch between two effects.
- When the music scene ends, the lights return to their state before, and the effect a light had
  before the first rule comes back (for WLED e.g. *Solid*).

In a service call the rules are part of `music`:

```yaml
music:
  color_rules:
    light.wled_strip:
      - colors: [red, orange, yellow]
        effect: Fire 2012
      - colors: [blue, turquoise]
        preset: Party
```

## What happens when

| Situation | What the lights do |
|---|---|
| You select the scene while music is playing | Colors of the current cover, right away |
| You select the scene while no music is playing | Nothing yet. The colors come with the first cover |
| A new song with a new cover | New colors after about 5 seconds (skipping through songs does not make the lights flicker) |
| A new song with the same cover | The colors move to other lights, so the change is visible |
| A cover without colors (black and white, grey, a radio logo) | The colors stay as they are |
| A cover with only one or two colors | Close shades are added, so a dynamic scene still has something to change between |
| A short pause, e.g. between two songs | Nothing |
| Speaker *Any speaker that is playing*: music in another room | That cover. If several play, the one that started last |
| Speaker *Any speaker that is playing*: that speaker stops, another one still plays | The scene follows the other one instead of ending |
| The music stops or moves to another room | After 30 seconds the lights return to their state before the music scene (also *off*) |
| … with **Keep the lights on when the music stops** | The lights stay on in their last colors (a dynamic scene stops moving them) and the scene waits. When the music plays again, it goes on with the cover playing then. Another scene, Stop or turning the lights off ends it as usual |
| You select another scene on these lights – a scene of Scene Studio or a scene of Home Assistant (`scene.turn_on`, `scene.apply`) | The music scene ends, nothing is restored |
| You stop it: the stop button of the panel, `stop_dynamic_scene`, `stop_dynamic_scenes_for_targets` or `stop_all_dynamic_scenes` | The music scene ends, the lights stay as they are |
| You dim a light or change its color yourself | The music scene goes on; the next cover sets its colors again |
| You (or a motion light) turn all lights of the scene off | The music scene ends, nothing is restored. Lights turned on later are normal light |
| … with **Continue when the lights come back on**: they come back on within 30 minutes (switch, motion light, app) while the music still plays | The music scene continues with the cover playing **now** |
| … they come back on and no music plays anymore, or another scene was started on them, or it was stopped | The music scene is over |
| Home Assistant restarts | Running music scenes are forgotten, like dynamic scenes. Select the scene again |

The lights only return to their state before if the music scene actually changed them.

## Starting by itself

**Start by itself when music starts** decides whether the scene also starts without being selected:

| Option | The scene starts when … |
|---|---|
| **Never** (default) | … you select it. Music alone never changes the lights |
| **Follow** | … music starts on the speaker **and** a music scene is already active in another room |
| **Always** | … music starts on the speaker |

A music scene you ended yourself (another scene, stop, lights off) does not start by itself again
while that music goes on – only after the speaker was silent for 30 seconds. A new song is not a
new start, also with speakers that report a short pause between two songs.

By default it starts by itself only if **no light of the scene is on**. A room that is lit (with
another scene, for reading, …) is left alone. Turn on **Also when a light is already on** if the
music scene should take over anyway.

## Examples

### Music in the living room

*Living room music*: preset **Music**, lights of the living room, **Dynamic**, start by itself
**Never**.

You start a playlist on the living room speaker and tap *Living room music* in the panel or on the
room card. The lights take the colors of the cover and change with every album. When you stop the
music in the evening, the living room goes back to the scene that was on before, 30 seconds later.

### The light follows the music

You use Sonos groups or an integration that moves the music with you from room to room (e.g. a
"follow me" automation based on motion sensors).

- *Living room music*: start by itself **Never** – you start it yourself on the sofa.
- *Kitchen music*, *Bedroom music*, *Office music*: start by itself **Follow**.

You start the music scene in the living room and walk into the kitchen. The music starts on the
kitchen speaker, a music scene is active in the living room, so *Kitchen music* starts as well, if
the kitchen lights are off. When the living room speaker stops, the living room returns to its state
before after 30 seconds. Without an active music scene somewhere, music in the kitchen does not
change the kitchen lights.

### Party

*Party*: preset **Music**, all lights of the living room and the kitchen, **Dynamic** with
[per-light timing](Per-light%20timing.md) (e.g. 5–15 s), start by itself **Always**, **Also when a
light is already on**.

As soon as music plays on the speaker, all these lights follow the covers, no matter what was on
before. When the party is over and the music stops, everything returns to the state before.

### Keep a lamp out of it

A cabinet light, a reading lamp or a light strip that should never be touched: open the scene, tap
**Don't control** next to the lamp under *Lights of this scene* and save. Lights that are not controlled are not turned
on, off or changed – see [Lights of a scene](Lights%20of%20a%20scene.md). With a percentage per
light, a long LED strip can follow the music at 20 % while the other lights are at full brightness.

### The cover once, without a scene

In the **Presets** tab, choose the lights and tap **Music**: the lights take the colors of the cover
that is playing in their room right now, once (or as a dynamic scene with *Dynamic*). They do not
change with the next cover. Without music nothing happens.

The same works in automations with `apply_preset` and the ID of the Music preset:

```yaml
action: scene_studio.apply_preset
data:
  preset_id: b1c7e3d2-2f4a-4c39-9d7e-6a1f0c5e8b42   # Music
  targets:
    area_id: living_room
```

## In automations

A music scene is turned on like any scene:

```yaml
action: scene.turn_on
target:
  entity_id: scene.living_room_music
```

Example: start the music scene when the speaker starts playing in the evening and the room is used:

```yaml
triggers:
  - trigger: state
    entity_id: media_player.living_room
    to: playing
conditions:
  - condition: sun
    after: sunset
actions:
  - action: scene.turn_on
    target:
      entity_id: scene.living_room_music
```

(The same can be done without an automation with **Always**; an automation is useful for extra
conditions like the time of day.)

Saving a music scene with a service – `music` is optional, without `media_player` the speaker of
the room is used:

```yaml
action: scene_studio.save_scene
data:
  name: Kitchen music
  preset_id: b1c7e3d2-2f4a-4c39-9d7e-6a1f0c5e8b42   # Music
  targets:
    area_id: kitchen
  dynamic: true
  interval: 30
  music:
    media_player: media_player.kitchen   # optional; "any": whichever speaker is playing
    auto_start: follow                   # never (default), follow or always
    when_on: false                       # also when a light is already on
```

## Good to know

- Any media player that shows a cover in Home Assistant works (Sonos, Spotify, Apple TV, …). The
  cover is read through Home Assistant, the same picture the media player card shows.
- TV sound, line-in and many radio stations have no cover or just a logo: the lights stay as they
  are.
- The colors are taken from the colorful parts of the cover. Black, white and grey are left out,
  small but strong accents count.
- Lights that can only do white get the matching color temperature, as with every preset.
- A music scene does not turn on a light by itself unless it starts by itself (*Follow* or
  *Always*) – selecting a scene without music changes nothing.
- The panel shows a running music scene with its name and the cover that is playing.
