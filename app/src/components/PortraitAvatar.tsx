import raw from "../assets/hera.svg?raw";
import type { AvatarState } from "../lib/events";

interface Props {
  state: AvatarState;
  emotion: string | null;
}

const HAPPY = /happy|joy|excited|playful|love|cheer|amused/;
const SAD = /sad|down|tired|upset|cry|lonely/;

/**
 * Vector anime avatar. The SVG is inlined so state classes can drive its
 * parts: blink lives in the file, speech and mood are set from here.
 */
export function PortraitAvatar({ state, emotion }: Props) {
  const mood = (emotion ?? "").toLowerCase();
  const classes = [
    "portrait-avatar",
    `pa-state-${state}`,
    HAPPY.test(mood) ? "pa-happy" : "",
    SAD.test(mood) ? "pa-sad" : "",
  ]
    .filter(Boolean)
    .join(" ");

  return <div className={classes} dangerouslySetInnerHTML={{ __html: raw }} />;
}
