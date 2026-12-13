# Tempo
Make music: instruments, drummers, loops, recording and a mixer.

## Starting a song
Pick a template: Songwriter (piano, bass, drummer), Beat Maker, Band, Voice and Podcast, or an empty song. Tempo saves as you go; each song is a folder in Music/Tempo, with its recordings, so it can be copied whole.

## Tracks and regions
Each track is an instrument, a drummer or a recording. Its regions are the pieces of music on it: drag them to move, drag their ends to make them longer or shorter. Ctrl+D copies the picked region; Ctrl+T cuts it at the playhead; Delete takes it away.

## Playing and recording
Space plays and stops; Return goes back to the start. R records: notes from the keyboard at the bottom, your computer's keyboard (Ctrl+K, then A to ; are the white keys and W, E, T, Y, U, O, P the black ones), a MIDI keyboard plugged in, or your microphone on an audio track. C turns the cycle on, to go round a part again and again; K turns the metronome on and off. Hear Myself (in a microphone track's Smart Controls) lets you hear yourself as you record (use headphones: with speakers it howls). A MIDI keyboard plugged in while Tempo is open is found by itself; every channel it sends plays the picked track.

## The piano roll
Double-click a region to open it. Click to add a note, drag to move it, drag its end to change how long it lasts; how hard it's played is the bar underneath. Quantize puts notes on the beat.

## Drums
A drummer plays by itself: drag on the pad: further right plays busier, higher hits harder; pick a style (pop, rock, hip hop, house, funk, trap) and a kit. A fill comes every fourth bar. For your own beat, the drum grid has a row for each drum and a step for each sixteenth.

## Loops
The Loops drawer has chord progressions, bass lines, beats and melodies to start from. Click one to hear it, drag it onto the song to use it. They follow the song's key and speed.

## Instruments and smart controls
Fifteen instruments: pianos, organ, pads, strings, leads, basses, guitar, brass and three drum kits. The smart controls shape each one with a few knobs (brightness, attack, release and so on), and each track can have effects: EQ, compressor, drive, chorus, delay and filter.

## The mixer
A fader, pan, mute and solo for every track, with meters. Each track sends as much as you like to the shared reverb and echo. Press A (or the A button above the tracks) to show volume automation: click on a track's line to add a point, drag it, double-click to take it away. A limiter on the output stops the mix clipping.

## Sharing
Export makes WAV, FLAC, MP3, AAC or Ogg in Music/Tempo Exports, or stems (a file for each track) for another studio, or a MIDI file of the notes. MIDI files and sounds can be brought in, too: drop them on the window.

Export › For a Game writes the song, each section or each region as files a game engine takes. Choose a Folder picks where they go (Music/Tempo Exports otherwise); in a Godot or Unreal project, Tempo offers the folder its sound goes in. Files of the same name there are replaced.

## Sections
Mark the parts of your song with + above the bars: Intro, Verse, Chorus and so on, named as you go (double-click one to rename it, drag its end to make it longer). Pick a section to copy it straight after itself, move it earlier or later, or delete it with its music (the rest of the song closes up). Removing a marker keeps the music.

## Stacks
Ctrl-click the tracks you want together, then press Stack: they play into one stack with its own effects, fader and sends, shown above them. Click the stack's icon to fold its tracks away. Any track can be sent into a stack from Smart Controls (Plays Into).

## Drawing any knob over time
Press A, or the A button above the tracks, for automation lanes. Click the name under a track to pick what its lane draws: volume, pan, the reverb and echo sends, or any knob of its effects (a filter opening up, a delay getting wetter). Click to add a point, drag it, double-click to take it away.

## Ducking
Duck Under… in Smart Controls makes a track dip whenever another plays: the bass under the kick, the music under a voice. Any compressor can listen to another track the same way (Listens To).

## Editing recordings
Pick a recording and the Region bench opens: gain, fades in and out, reverse, transpose (the timing stays), and follow the song's tempo (the pitch stays).

## Takes and comping
Turn the cycle on (C) and record: every time round becomes a take. Click a take to use it (press play to hear it), or drag across the best part of each take to comp them together. Keep This and Flatten lets the other takes go.

## The sampler
Drop any sound on Instruments (or on Smart Controls) and play it across the keys: Tempo hears its note, so it stays in tune. Choose Held or One Shot, and trim its start and end with the − and + beside Starts and Ends. Drop a sound on a drum's name in the drum grid to play your own sound on that drum.

## Arpeggiator and chords
In Smart Controls, the arpeggiator plays held notes one at a time, in time with the song (up, down, up and down, as played or random, over one to three octaves). The chord trigger turns one finger into a chord: a fixed shape, or the chords of the song's key.

## Groove
Pick a MIDI region and open the region pane: Swing pushes every other eighth (or sixteenth) late, from straight at 50 % to a triplet feel at 66 % and beyond; Humanize moves each note a little off the grid and a little softer or harder, the same way each time. The notes stay where you wrote them; it's how they're played.

## Plugins
LV2 plugins installed on the computer show up as instruments and effects (Smart Controls). They run in a process of their own, so a plugin that crashes or stops responding doesn't take Tempo down: Tempo turns it off, says which one it was, and the track plays without it. It stays off (and out of the list) until plugins are installed, updated or removed. Plugins that crash while Tempo is looking for them are left out of the list too.

## Freezing and bouncing
A track heavy with plugins can be frozen (Smart Controls): its sound is drawn once and played from the file, light on the computer, with its fader, pan and sends still working. Change anything it depends on and it plays live again until you freeze it again. Bounce in Place puts the same sound on an audio track of its own beside it and mutes the original.

## Putting a recording in tune
Pick a recording, then Find the Notes: every note sung or played is found and drawn over the line as it was sung. Tune to the Key moves them all toward the song's key by as much as you like; drag a note to put it exactly on a pitch, double-click it to let it follow the key again. Make MIDI puts the notes on an instrument track.

## Drums to notes
Pick a drum recording and choose Drums to Notes: its kick, snare and hi-hat are heard (even when they're hit together) and written as notes on a drum track under it, as hard as they were hit. Pick any kit for them: with the recording playing too they double a thin kick, or mute the recording's region to keep only the notes. Check them: a hi-hat under a loud snare can hide.

## Finding the chords
Find the Chords (on a recording, or on a region of notes) works out its chords beat by beat, major and minor, and shows them over the region; click one to go to it. Play the Chords puts them on a pad on a new track under it, a low root and the chord held for each: a start for strings, or a bass line.

## Mastering
Beside the Mixer, Master My Song listens to the whole song and sets the master to it: its balance, its width, a gentle compressor, and as loud as where it's going (streaming, loud, podcast), never past −1 dB. Turn it off to hear the difference.
A reference song is one that sounds the way you'd like yours to: choose one, and Master Like It moves your balance toward it and makes your song as loud. Hear It in Place of Your Song plays the reference where your song is, turned to be just as loud, so you can compare what's left fairly.

## Scoring a film
Drop a film on Tempo (or Export › Score a Film…) and it's the song's picture: the Picture window shows it where the playhead is, its sound comes in on a track of its own, and −¼ s and +¼ s move where in the film the song starts. Ctrl+Shift+P hides and shows the window. Export › The Film, With the Music saves the film with your song under it (the picture as it is, not made again).

## The sound editor
Tempo also edits one recording on its own, as Audacity does: open a sound file with Open With › Tempo, the wave button in the toolbar or Open a Recording… (Make music), record a new one, or pick a recording in a song and choose Edit the Sound… (Done puts the edited sound back; the song's undo takes it out again).
Select with the mouse (Shift-click to stretch it, double-click a word to select just it). Space plays the selection, or from the cursor; the loop goes round it. Ctrl+X, Ctrl+C and Ctrl+V cut, copy and paste; Delete takes it out; Ctrl+T keeps only the selection; Ctrl+L makes it silent; Ctrl+D copies it straight after itself. Ctrl+= and Ctrl+− zoom (or Ctrl and the mouse wheel), Ctrl+E zooms to the selection and Ctrl+F shows all of it. R records into the cursor. Left and Right move the cursor a fiftieth of what's in view (with something selected, they go to its start or end and the selection lets go); Shift with them stretches the selection instead. Alt with them moves by a fixed 10 ms whatever the zoom, for trimming an edge closely. Measure the Selection (under Check) gives its peak, its average level and its loudness.

## Check and Clean Up Voice
As it opens, Tempo listens to the recording and says what it needs for where it's going (a podcast, a video, an audiobook, radio and TV, or music): its loudness, its peaks, background noise, hum, clicks, clipping, a waveform off its centre, long pauses. Each has a Fix. Clean Up Voice does what a spoken recording usually needs in one go: rumble and hum out, the noise lowered as far as it needs, clicks fixed, esses softened and the loudness set. Preview plays it first.

## Effects
Clean Up: reduce noise (found by itself, or select some noise alone and press Learn the Noise), a noise gate, remove clicks, remove hum, repair clipping, cut rumble, soften esses, centre the waveform, shorten pauses and bleep a word out. Volume: louder or quieter, normalise peaks, set loudness (LUFS), fades, a compressor and a limiter. Tone: bass, middle and treble, a graphic EQ, cut the lows or highs, and a telephone voice. Time & Pitch: speed, tempo, pitch, reverse and repeat. Space: echo and reverb. Make: a tone, noise or silence. Each works on the selection, or on all of it when nothing is selected; Preview plays it first, and Ctrl+R runs the last one again.

Noise Gate turns down quiet sounds between words, such as room noise, breaths and lip sounds. *Quieter than* sets the level at which the gate opens and lets sound through at full volume. *Lower it by* sets how much the gate turns down quiet sounds when fully closed (100 dB makes them nearly silent). *Opens* sets how far ahead of a sound the gate starts opening. *Stays open* sets how long it waits after the sound ends, and *Closes over* sets how long it takes to fade down.

Graphic EQ (Tone) has ten sliders, one per octave from 31 Hz (deep bass) to 16 kHz (the air at the top). Drag one up to make that part of the sound louder, or down to make it quieter, by up to 12 dB; double-click a slider, or press 0, to set it back to 0. With the keyboard, Up and Down move a slider half a decibel and Page Up and Page Down 3 dB. A preset sets all ten at once: Flat, Bass Boost, Treble Boost, Voice (clearer speech), Telephone, Loudness (for quiet listening), Less Bass and Less Treble. *Lower the volume so it doesn't clip* (on to begin with) turns the whole result down if a boost would distort, and says by how much; *Then louder or quieter by* changes the overall volume afterwards. Reset makes it flat again, and one Undo takes it off.

## The spectrogram
The spectrogram (beside the waveform, or on its own) shows every frequency and how loud it is over time. With the Box tool, draw a box around a sound that shouldn't be there (a phone, a cough, a squeak) and make just those frequencies quieter, or remove them. Zoom right in and the Draw tool draws the samples themselves, to fix a single click by hand.

## Labels, saving and many files
Ctrl+B adds a label (a spot, or the stretch selected); Label Every Stretch of Sound makes one for each stretch between pauses, and Save Each as Its Own File saves them one file each. Save writes over the file in its own format; Save a Copy saves WAV, FLAC, MP3, AAC, Ogg or Opus beside it, all of it, the selection or each label. The effects you use are kept in order: save them as a recipe (Recipes), and run it on this recording or on many files at once (Many Files), each saved into a Cleaned folder beside it.
