import { useEffect, useRef } from "react";
import * as PIXI from "pixi.js";
import { Live2DModel } from "pixi-live2d-display/cubism4";
import type { AvatarState } from "../lib/events";

// The package looks for a global PIXI when it initialises its internal ticker.
(window as unknown as { PIXI: typeof PIXI }).PIXI = PIXI;

const MODEL_URL =
  (import.meta.env.VITE_AVATAR_MODEL as string | undefined) ?? "/models/haru/Haru.model3.json";

// Haru ships F01–F08. The mapping is a starting point; swap names for your model.
const EXPRESSIONS: Record<string, string> = {
  happy: "F01",
  joy: "F01",
  excited: "F01",
  calm: "F02",
  tender: "F02",
  sad: "F03",
  down: "F03",
  angry: "F04",
  annoyed: "F04",
  surprised: "F05",
  curious: "F05",
  shy: "F06",
  embarrassed: "F06",
  thinking: "F07",
  playful: "F08",
};

interface Props {
  state: AvatarState;
  emotion: string | null;
  onError?: () => void;
}

export function AvatarStage({ state, emotion, onError }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const appRef = useRef<PIXI.Application | null>(null);
  const modelRef = useRef<Live2DModel | null>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    let disposed = false;
    const app = new PIXI.Application({
      backgroundAlpha: 0,
      antialias: true,
      resolution: window.devicePixelRatio || 1,
      autoDensity: true,
      resizeTo: host,
    });
    appRef.current = app;
    host.appendChild(app.view as HTMLCanvasElement);

    const fit = () => {
      const model = modelRef.current;
      if (!model) return;
      const viewW = app.renderer.width / app.renderer.resolution;
      const viewH = app.renderer.height / app.renderer.resolution;
      const modelW = model.internalModel.width;
      const modelH = model.internalModel.height;
      const scale = Math.min(viewW / modelW, viewH / modelH) * 1.12;
      model.scale.set(scale);
      model.x = (viewW - modelW * scale) / 2;
      model.y = viewH - modelH * scale + viewH * 0.04;
    };

    const observer = new ResizeObserver(fit);
    observer.observe(host);

    Live2DModel.from(MODEL_URL, { autoInteract: false })
      .then((model) => {
        if (disposed) {
          model.destroy();
          return;
        }
        modelRef.current = model;
        app.stage.addChild(model);
        fit();
        model.motion("Idle").catch(() => undefined);
      })
      .catch((cause) => {
        console.warn("Live2D model failed to load", cause);
        onError?.();
      });

    // Mouth movement while she speaks. Replace with real audio amplitude later.
    let frame = 0;
    const tick = () => {
      const model = modelRef.current;
      if (!model) return;
      frame += 1;
      const speaking = stateRef.current === "speaking";
      const value = speaking ? (Math.sin(frame * 0.45) * 0.5 + 0.5) * 0.85 : 0;
      try {
        const core = model.internalModel.coreModel as unknown as {
          setParameterValueById: (id: string, value: number) => void;
        };
        core.setParameterValueById("ParamMouthOpenY", value);
      } catch {
        // A model without that parameter simply keeps its own mouth motion.
      }
    };
    app.ticker.add(tick);

    return () => {
      disposed = true;
      observer.disconnect();
      app.ticker.remove(tick);
      app.destroy(true, { children: true, texture: false });
      appRef.current = null;
      modelRef.current = null;
    };
  }, [onError]);

  useEffect(() => {
    const model = modelRef.current;
    if (!model) return;
    if (state === "thinking") model.motion("Idle").catch(() => undefined);
    if (state === "speaking" || state === "listening") {
      model.motion("TapBody").catch(() => undefined);
    }
  }, [state]);

  useEffect(() => {
    const model = modelRef.current;
    if (!model || !emotion) return;
    const name = EXPRESSIONS[emotion.toLowerCase()];
    if (name) model.expression(name).catch(() => undefined);
  }, [emotion]);

  return <div className="avatar-live2d" ref={hostRef} aria-label="Hera avatar" />;
}
