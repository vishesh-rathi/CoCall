import { DOCKED_INSET } from "@/components/ask/AskDock";
import { useMediaQuery } from "@/hooks/useMediaQuery";

/**
 * How the meeting's page shares the window with the list of meetings and Ask. It makes room for
 * Ask only where that docks; elsewhere it's a sheet over the page.
 */
export function useMeetingLayout(hasMeeting: boolean, ask: { open: boolean; docks: boolean }) {
  const docked = hasMeeting && ask.open && ask.docks;
  // Beside the page, the list of every meeting, where it still leaves the Transcript room.
  const railShown = useMediaQuery(docked ? RAIL_WHEN_DOCKED : RAIL_WHEN_UNDOCKED);
  return {
    inset: docked ? DOCKED_INSET : undefined,
    railShown,
    fit: docked ? FIT_WHEN_DOCKED : FIT_WHEN_UNDOCKED,
  };
}

const RAIL_WHEN_UNDOCKED = "(min-width: 1280px)";
const RAIL_WHEN_DOCKED = "(min-width: 1800px)";

// Literal class lists, so Tailwind finds every one of them. With Ask docked there's less width,
// so the side panel joins the Transcript one breakpoint later and sits under it until then. On
// large monitors the page and the panel widen a step.
// Side by side, the page is held to the window and never scrolls as a whole: each column is as
// tall as what it holds until it reaches the window's bottom, then scrolls inside. Stacked, on
// narrower screens, the page scrolls as usual. Undocked, the side panel stops short of the floating
// Ask button at the window's bottom right, so the button never covers it.
const FIT_WHEN_UNDOCKED = {
  columns:
    "lg:grid-cols-[minmax(0,1fr)_21rem] xl:grid-cols-[minmax(0,1fr)_23rem] min-[1920px]:grid-cols-[minmax(0,1fr)_26rem]",
  page: "lg:h-dvh lg:overflow-hidden",
  body: "lg:min-h-0",
  main: "lg:flex lg:min-h-0 lg:flex-col lg:pb-6",
  grid: "lg:min-h-0 lg:flex-1 lg:grid-rows-[minmax(0,1fr)]",
  column: "lg:flex lg:max-h-full lg:min-h-0 lg:flex-col",
  card: "lg:max-h-full",
  side: "lg:max-h-[calc(100%-3.75rem)]",
};
const FIT_WHEN_DOCKED = {
  columns:
    "xl:grid-cols-[minmax(0,1fr)_21rem] 2xl:grid-cols-[minmax(0,1fr)_23rem] min-[1920px]:grid-cols-[minmax(0,1fr)_25rem]",
  page: "xl:h-dvh xl:overflow-hidden",
  body: "xl:min-h-0",
  main: "xl:flex xl:min-h-0 xl:flex-col xl:pb-6",
  grid: "xl:min-h-0 xl:flex-1 xl:grid-rows-[minmax(0,1fr)]",
  column: "xl:flex xl:max-h-full xl:min-h-0 xl:flex-col",
  card: "xl:max-h-full",
  side: "xl:max-h-full",
};
