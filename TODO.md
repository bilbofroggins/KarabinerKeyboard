- Do an extensive code review, as if you are a principal engineer
- Add an 'x' button to the download/install new version dialouge if user doesn't want to update.
- Allow multiple keyboard overrides:
  Right now, you can only have a single keyboard. This is to support the case for completely different keyboard settings to be named/saved.
  Also, when creating a new keyboard, you should be able to start with different templates. For example, a normal mac layout vs one with a keypad. This would also require supporting the keypad keys. Ideally, this can be in some sort of configuration file, so people with custom keyboards could just create one for their keyboard and upload it as something like a community keyboard file for other people to download without requiring me to shove every layout in the binary.
- When trying to bind caps lock, you have to press it twice because we're detecting key release, which only happens for caps lock if pressed twice. Let's think of a solution for this.
- Make the tilde key the same as the planck numpad key in my setup. For planck, I have the config in ~/Tools/qmk_planck/keymap.c and it uses a one shot shift mod for if that key is held and released when nothing else gets pressed. I have something kind of similar in karabiner keyboard, which is the LT type, but I don't think it allows for things like one-shot where it wait's for the next keypress to mod it. I also have it work with the tab key so that I can jump by multiple words using the arrow keys in the tab layer. Come up with a plan for this support.

