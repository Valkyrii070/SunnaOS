# Flipbook
2D animation, drawn and tweened, the way Adobe's Animate (once Flash) works.

## Drawing
The tools down the left: Choose and move (V), Brush (B), Paint Bucket (K), Pen (P), Rectangle (R), Ellipse (O), Line (N), Text (T), Eraser (E), Eyedropper (I), Motion Path (M), Camera (C) and Hand (H). A tool's letter works wherever the keyboard is, except while you type a name or a label. Shift draws squares and circles. The two swatches under the tools are the fill and the line: click either to pick a colour (or None). The line's width is in the tool's options at the top. With something chosen, a colour changes it.

The Paint Bucket fills a space closed off by lines (it goes under them); Close gaps, in its options, closes small or large gaps in the lines for it. The Pen clicks corners and drags curves: click the first point to close the shape, or press Enter (or double-click) to leave it open. The Eyedropper takes a colour from the stage. Text: pick its size in the tool's options (24 to 200 points), click where it goes, type, and press Enter. Chosen afterwards, a text's size changes the same way, and Edit Words (or double-clicking it) lets you type its words again.

## Choosing, moving, sizing, turning
With Choose and move, click a drawing to choose it (Shift-click for more), drag it to move it, drag a corner to size it, and drag the knob above it to turn it (Shift: in steps of 15°). The arrow keys nudge it; Delete takes it away; Ctrl+D duplicates it.

## The timeline
Each layer is a row of frames; the first layer is drawn on top. A dot is a keyframe: filled when something is drawn on it. Click a frame to go to it, and use , and . to step. F6 makes a keyframe holding what the frame shows, F7 an empty one, F5 adds a frame, and Shift+F5 takes away the chosen frames (one, or the whole run you chose). Drawing or moving something on a frame between keyframes makes a keyframe there first. Drag chosen frames along the row to move them (Alt-drag copies them); dropping them on a keyframe replaces its drawings, and Flipbook says so (Undo brings them back). A long animation scrolls sideways: turn the wheel sideways, or Shift and the wheel, or drag the bar under the frames. While it plays, the frames follow the playhead.

From the keyboard, Tab reaches each layer's name: Return picks it, and the Menu key (or Shift+F10) opens its menu.

## Tweens
Right-click a frame and choose Create Move Tween: everything that's in both that keyframe and the next moves, turns, grows, fades and changes colour between them. The usual way: draw on frame 1, go further along, move what you drew, then make the tween on frame 1. Steady, Speed Up, Slow Down and Smooth easing are in the same menu, and More Easing… draws your own curve. With the Motion Path tool, draw the way it should travel.

## Playing, onion skin, layers
Enter plays (Loop repeats it). Onion Skin shows the drawings before in blue and after in orange, faintly: how many each way (none to four) is set beside Onion at the bottom. The buttons over the layers add layers, folders, sounds and the camera, move a layer up or down, and delete it (Duplicate is in a layer's menu); the eye hides one and the lock keeps it from changes. A folder hides, fades and locks what's in it, sounds too: a hidden folder's sounds aren't heard, here or in an export. Length (at the bottom) makes the animation half a second shorter or longer; beside it, the frames each second.

## Saving and exporting
Your animation is saved as you go in Documents (Ctrl+S saves now), as a .hanim file. Save As (Ctrl+Shift+S, in the ⋯ menu) puts it somewhere else or under another name, and that copy is then the one you work on. If it can't be saved (a full disk), Flipbook keeps a copy beside its own files and says where; it doesn't close, or open another animation, until the one open is safe.

Export makes an MP4 or WebM video with its sound (in Videos), a GIF, an animated WebP or PNG, an animated SVG, a sprite sheet for games (a PNG, a JSON of where each frame is, and a Godot SpriteFrames .tres), or a folder of PNG frames (in Pictures). In the same menu: a see-through background, the size (25% to 400%), and only the chosen frames. The × beside the export's percentage stops it.
