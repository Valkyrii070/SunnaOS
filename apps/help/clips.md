# Clips
Edit video the way the professionals' editors do: footage in a library, tracks on a timeline, colour, titles, sound and transitions, and what you see is exactly what you get.

## Projects
You can have as many projects as you like. Each is kept in its own folder in Videos › Clips › Projects, where you can see it in Files, and is saved as you go. Your footage stays where it is: a project only remembers where its files are, and nothing is copied or moved.

Projects (Ctrl+O), under the library before Import, lists them newest first, with when each was last edited and how long it is. Click one to open it; the project you were in is already saved. Beside each one: Duplicate makes a copy beside it, Rename gives it a new name (a name another project has is turned away), Backups… opens an earlier version of it, and Delete moves it to the Trash after asking. Your footage files aren't touched. Typing a new name in the film's name box (click empty timeline) renames the project too.

New Project (Ctrl+N, or in the project's panel) starts another, empty or as a copy of one you already have, such as an intro you made once. Give it a name, or it's called My Movie. The project you were in stays saved, and Projects opens it again.

Clips keeps backups of each project by itself: one when it opens, then one every ten minutes at most while you edit, keeping the newest 20. Choosing a backup opens it as a new project, so nothing is written over.

If you open a project whose footage has been moved, Clips says so at once, and Find Missing looks for it (see When footage goes missing).

If you used Clips before projects came in, the first time it starts it moves your one project into Videos › Clips › Projects and tells you. It checks the moved copy matches exactly before it puts the old file aside, renamed (it's never deleted). If the move can't be done, Clips keeps working from the old place, says so, and tries again next time.

## Bring in footage
Press Import, or drop files or folders on the window. They go into the library on the left, sorted into bins (Footage, Music). 4K clips can get light stand-in copies: press Make Proxies and editing stays smooth; the finished video always uses the originals.

## Put clips on the timeline
Drag from the library onto a track, or double-click to add to the end of V1 (the main track) or the music track. Video tracks stack: V2 and above sit over V1, for picture-in-picture, logos and titles. Sound tracks sit underneath.

## Move, trim and cut
Drag a clip to move it (it snaps to cuts, markers, beats and the playhead; N (or the Snap button, on a wide window) turns that off). Drag either end to trim it. With Ripple on, what follows moves up to close the gap. B is the blade: click a clip to cut it there; S cuts everything under the playhead. Delete removes; Shift+Delete closes the gap too. Ctrl+D duplicates; Ctrl+Z undoes.

## Play and find your place
Space plays and pauses. L plays too; press it again to go twice, four, then eight times as fast. J does the same backwards, K stops, and pressing the other way slows down a step first. The arrow keys step a frame, Shift+arrows a second, Up and Down jump between cuts. M drops a marker.

## Place: size, position, see-through, keyframes
Pick a clip and use Place: size, position, turn, see-through, crop, fades. Press ◆ beside a setting to keep its value at the playhead; move the playhead, change it and press ◆ again, and it animates between them.

## Colour
Exposure, contrast, colour strength, warmth and tint, three colour wheels (shadows, midtones, highlights), a LUT (any .cube file in Videos/LUTs, Downloads or Documents) and scopes (waveform, vectorscope, histogram) for the frame under the playhead.

Curves (under the scopes' neighbour in Colour) bend the brightness of everything, or of red, green or blue alone: click to add a point and drag it, double-click a point to take it away. Lifting the middle brightens the midtones; an S shape adds contrast.

## Effects and speed
Blur, sharpen, vignette, black and white, mirror, upside down and grain clean-up. Speed from ¼× to 8×, keeping voices natural.
Steady shaky footage (in Effects) smooths a handheld shot. A quick version plays at once; meanwhile Clips works out how the camera moved and makes a carefully steadied copy, which the viewer and the export use as soon as it's ready. Stronger follows the camera's path less closely and zooms in a little more to hide the edges.

## Sound
Volume (with keyframes), fades, silence and clean-up of background noise per clip. In the project's settings (click empty timeline), the music can turn itself down whenever someone talks, and the finished video's loudness can be evened out for the web.

## The mixer
Mixer (in the timeline's bar) puts a channel for every track where the library was: a fader for the whole track's level, pan from left to right, M to mute it and S to solo it (hear only the soloed tracks). The meters show how loud each track is under the playhead. Double-click a fader or pan to put it back. The export hears exactly what the mixer does.

## Captions
Captions sit on their own track at the top, as words in a box at the bottom of the picture. Captions in the timeline's bar adds one at the playhead, brings in an .srt or .vtt file, or saves them as .srt or .vtt (for video sites). When you make the video, they're burned in and saved beside it as an .srt file too.
Write Them from Speech listens to the film and writes the captions for you, on this computer (nothing is sent anywhere). It needs whisper.cpp with a speech model, or the faster-whisper package. Read them through afterwards: names and quiet words get misheard.

## Titles
T (or Title) adds words on a layer at the playhead: lower third, big title, heading or subtitle. Pick the title and open its Title tab to set the size, placement and shadow. Pick a font from the list, or type in *Any installed font* and pick a match. If the project's font is missing, Clips shows a warning and uses Inter or another plain font.

Click a swatch to colour the letters, or type a colour code such as #FF8800 and press Enter. With *Band behind the words* on, set the band's colour the same way. Turn on *Outline* to give the letters a border, then set its thickness and colour. Clips uses these styles in both the preview and the exported video.

## Transitions
Pick a clip and choose how it goes into the next: cross dissolve, wipes, circle, clock, barn door or diagonal, and how long. A transition uses a little footage from beyond the cut; if there isn't any, the clips overlap and the film gets that much shorter.

## Make the video
Export (Ctrl+E): Best for sharing (H.264), Smaller file (H.265), For the web (AV1), Editing master (ProRes 422 HQ), With Eclipsa Audio (H.264 with IAMF sound, YouTube's immersive audio), or sound only (AAC, or an uncompressed WAV), at the project's size or another, in high, medium or small quality. It goes to Videos/Clips, never over another file; if there isn't room for it there, Clips says so before it starts. Save as an MLT Project (in the project's panel, with nothing picked) hands the edit to Shotcut or Kdenlive.

## Easing
Between keyframes, things can start slowly, end slowly, both, or hold still and jump: pick it under Between Keyframes on the Place tab.

## Sound effects
On the Sound tab: Clear Voice takes away rumble, adds a little presence and evens the level; the compressor evens out loud and quiet; low, middle and high change the tone; and an echo.

## Multicam
Filmed the same moment with two to four cameras? Pick their clips (Ctrl-click) and press Multicam: Clips lines them up by their sound. Play it, and press 1 to 4 (or click an angle) to cut to that camera. Pick which camera's sound to use. Flatten turns it back into ordinary clips.

## Following something that moves
On the Effects tab, press Draw a Box Round It and draw a box round something in the picture: Clips follows it as it moves. Pixelate it (faces, number plates), or add a title that moves with it. A title or picture above can follow it too, from its Place tab.

## Insert and overwrite
Click something in the library to pick it (its edge lights up), then press Insert ( , ) or Overwrite ( . ). Insert puts it in at the playhead and moves everything after it along, on every track that isn't locked, so nothing falls out of step. Overwrite puts it over whatever was there on its track and moves nothing. Mark In and Out first (I and O) and it fills exactly that stretch; Alt+X (or double-clicking the marked stretch on the ruler) clears it. Double-click any knob, colour wheel, pan or fader to set it back to where it started. Shift+Z (or Fit, beside the zoom on a wide window) shows the whole film; double-click Fit for the usual zoom.

## Blending layers
A layer (V2 and above) normally covers what's under it. Click the small word under its name to change how they meet: Screen and Add for light leaks, fire and anything shot on black; Multiply and Darken for shadows and textures; Overlay, Soft Light and Hard Light for contrast; Difference for lining two shots up.

## Backwards
On the Speed tab, Play it backwards runs a clip's footage and sound in reverse. It still trims, cuts and slips as you'd expect: its start is now the later footage. A clip with speed changes, held frames or motion tracking can't go backwards until those are cleared.

## A frame as a picture
The camera button under the viewer (Ctrl+Shift+S) saves the frame under the playhead as a picture in Pictures/Clips, at the film's full size.

## When footage goes missing
If a file is moved, renamed or on a drive that isn't plugged in, its library tile says missing and its clips show a dark red card with its name; everything else still plays. Press Find Missing: Clips looks for it by name in Videos, Music, Pictures, Downloads, Documents, the Desktop and plugged-in drives. If it's somewhere else, drop the file on the window and Clips picks up where it left off.

## Editing by what's said
Pick a clip with someone talking and open Words. Write Down What's Said listens to its footage, on this computer, and writes every word with its time (it needs whisper.cpp with a model, or the faster-whisper package). Then cut by the words, like editing text: click a word to go to it, Shift-click to pick up to another, Ctrl-click to pick more, and Cut Words takes them out and closes up the gap. Cut the Ums takes out every um, uh and er at once (they're marked in amber). The words are kept with the footage, so every clip of it can be cut this way, and undo brings anything back.

## Adjustment layers
Adjustment (in the top bar) puts a layer over the shot under the playhead. Its Colour and Effects change everything under it, for as long as it lasts: grade a whole scene at once, or fade it to black and white. Stretch it, move it and cut it like any clip; what's on tracks above it isn't changed. Layers can sit over other layers.

## One colour on its own
In Colour, One Colour changes a single range of colour and leaves the rest: pick Reds, Blues or any other (or click the strip), then turn it to another colour, make it stronger or weaker, or lighter or darker. How Wide a Range takes in more or fewer neighbouring colours. Greys and whites are left alone.

## Smooth slow motion
In Speed, slow a clip down and turn on Smooth Slow Motion: instead of showing each picture twice or more, Clips works out the pictures in between from how things move, in the background, for the part of the footage used. It plays as it was until they're ready. Footage filmed at a high frame rate is already smooth and needs none. Fast movement can smear a little at its edges.

## Chapters
Markers become chapters when you make the video: named by the markers (double-click one to name it, give it a colour or delete it), the first from the start. They're written into the video (players show them in their timeline) and beside it as a list video sites read from a description ("0:00 Start"). Turn them off in Make the Video.
