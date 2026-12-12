- Code review
- Allow multiple keyboard overrides
  Right now, you can only have a single keyboard. This is to support the case for completely different keyboard settings to be named/saved.
  Also, when creating a new keyboard, you should be able to start with different templates. For example, a normal mac layout vs one with a keypad. This would also require supporting the keypad keys. Ideally, this can be in some sort of configuration file, so people with custom keyboards could just create one for their keyboard and upload it as something like a community keyboard file for other people to download without requiring me to shove every layout in the binary.
- When trying to bind caps lock, you have to press it twice because we're detecting key release, which only happens for caps lock if pressed twice. Let's think of a solution for this.
