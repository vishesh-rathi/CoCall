import type { ChangeEvent, ComponentProps } from "react";

type Props = Pick<ComponentProps<"input">, "ref" | "accept" | "aria-label" | "disabled"> & {
  onPick: (file: File) => Promise<void>;
};

/** A hidden file input, for a button to open by clicking its `ref`. */
export function FileInput({ onPick, ...input }: Props) {
  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    // Cleared so picking the same file again, after a fix, still counts as a change.
    event.target.value = "";
    if (file) void onPick(file);
  }

  return <input type="file" className="hidden" onChange={handleChange} {...input} />;
}
