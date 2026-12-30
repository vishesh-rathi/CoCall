/**
 * Whether a key press belongs to an input method composing a word (Hindi typed in Latin letters,
 * say), so it isn't a command. Safari sends the Enter that confirms a word after the composition
 * has ended, told apart only by its key code, 229.
 */
export const isComposing = (event: KeyboardEvent): boolean =>
  event.isComposing || event.keyCode === 229;
