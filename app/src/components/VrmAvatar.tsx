import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import type { AvatarState } from "../lib/events";
import { speechState } from "../lib/speech";
import { AvatarLoader } from "./AvatarLoader";

interface Props {
  state: AvatarState;
  emotion: string | null;
  url: string;
  zoom: number;
  gesture?: { name: string; seq: number; duration_ms?: number } | null;
  onZoom?: (delta: number) => void;
  onPoke?: (region: string) => void;
  onError?: () => void;
}


const EMOTIONS: Record<string, string> = {
  happy: "happy",
  joy: "happy",
  excited: "happy",
  playful: "happy",
  amused: "happy",
  love: "happy",
  calm: "relaxed",
  tender: "relaxed",
  content: "relaxed",
  sad: "sad",
  down: "sad",
  tired: "sad",
  lonely: "sad",
  upset: "sad",
  angry: "angry",
  annoyed: "angry",
  frustrated: "angry",
  surprised: "surprised",
  curious: "surprised",
  shy: "relaxed",
  embarrassed: "surprised",
};

const REACTIONS: Record<string, { expression: string }> = {
  head: { expression: "happy" },
  chest: { expression: "surprised" },
  arm: { expression: "surprised" },
  body: { expression: "relaxed" },
};

export function VrmAvatar({ state, emotion, url, zoom, gesture, onZoom, onPoke, onError }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [ready, setReady] = useState(false);
  const [xrSupported, setXrSupported] = useState(false);
  const [inVr, setInVr] = useState(false);
  const xrToggleRef = useRef<(() => void) | null>(null);
  const stateRef = useRef(state);
  const emotionRef = useRef(emotion);
  const zoomRef = useRef(zoom);
  const gestureRef = useRef(gesture);
  const lastGestureSeq = useRef(0);
  const onZoomRef = useRef(onZoom);
  const onPokeRef = useRef(onPoke);
  const onErrorRef = useRef(onError);
  stateRef.current = state;
  emotionRef.current = emotion;
  zoomRef.current = zoom;
  gestureRef.current = gesture;
  onZoomRef.current = onZoom;
  onPokeRef.current = onPoke;
  onErrorRef.current = onError;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    setReady(false);
    setXrSupported(false);
    setInVr(false);

    let disposed = false;
    let vrm: VRM | null = null;
    const clock = new THREE.Clock();

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        alpha: true,
        antialias: true,
        preserveDrawingBuffer: true,
      });
    } catch (cause) {
      // No WebGL (software rasteriser, blocked context): show the portrait
      // instead of letting the whole view crash.
      console.warn("WebGL renderer unavailable", cause);
      onErrorRef.current?.();
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.domElement.style.display = "block";
    renderer.domElement.style.touchAction = "none";
    host.appendChild(renderer.domElement);

    // Optional immersive mode. Nothing changes for the desktop canvas until a
    // user starts a session; without navigator.xr the button never appears.
    renderer.xr.enabled = true;
    renderer.xr.setReferenceSpaceType("local-floor");

    const scene = new THREE.Scene();
    // The avatar lives in its own group so immersive VR can move her in front
    // of the viewer without disturbing the desktop framing.
    const avatarRoot = new THREE.Group();
    scene.add(avatarRoot);
    const camera = new THREE.PerspectiveCamera(
      30,
      Math.max(host.clientWidth, 1) / Math.max(host.clientHeight, 1),
      0.1,
      20,
    );

    scene.add(new THREE.HemisphereLight(0xffffff, 0x40404a, 2.4));
    const key = new THREE.DirectionalLight(0xfff2e6, 2.6);
    key.position.set(1.2, 2.2, 1.8);
    scene.add(key);
    const rim = new THREE.DirectionalLight(0xe0644c, 1.4);
    rim.position.set(-1.5, 1.4, -1.2);
    scene.add(rim);

    const lookTarget = new THREE.Object3D();
    scene.add(lookTarget);

    let yaw = 0;
    let targetY = 1.2;
    // Frame computed from the model's real bounds, so any window shape fits.
    let fitTop = 1.62;
    let fitBottom = 0.62;
    let fitWidth = 0.55;
    let reactionUntil = 0;
    let reactionKind: string | null = null;
    let gestureName = "idle";
    let gestureUntil = 0;
    let lastPoke = 0;
    let headBone: THREE.Object3D | null = null;
    let chestBone: THREE.Object3D | null = null;
    let hipsBone: THREE.Object3D | null = null;
    let leftArm: THREE.Object3D | null = null;
    let rightArm: THREE.Object3D | null = null;

    const resize = () => {
      // The headset owns the framebuffer while presenting; resizing the canvas
      // would only fight three's XR viewport.
      if (renderer.xr.isPresenting) return;
      const w = Math.max(host.clientWidth, 1);
      const h = Math.max(host.clientHeight, 1);
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host);

    /** How far back the camera must sit for this window's aspect ratio. */
    const distanceFor = (aspect: number) => {
      const vFov = THREE.MathUtils.degToRad(camera.fov);
      const height = Math.max(fitTop - fitBottom, 0.2);
      const vertical = height / 2 / Math.tan(vFov / 2);
      const hFov = 2 * Math.atan(Math.tan(vFov / 2) * Math.max(aspect, 0.05));
      const horizontal = fitWidth / 2 / Math.tan(hFov / 2);
      return Math.max(vertical, horizontal) * 1.12;
    };

    // ---------- optional WebXR ----------
    // Feature-detect instead of assuming a headset: navigator.xr can be absent
    // (plain browser, older webview) or present without immersive-vr.
    const xrSystem = navigator.xr ?? null;
    if (xrSystem) {
      xrSystem
        .isSessionSupported("immersive-vr")
        .then((supported) => {
          if (!disposed) setXrSupported(supported);
        })
        .catch(() => undefined);
    }

    // A double click during the permission prompt would otherwise request a
    // second session.
    let xrBusy = false;

    const toggleXr = async () => {
      if (xrBusy) return;
      if (renderer.xr.isPresenting) {
        xrBusy = true;
        try {
          await renderer.xr.getSession()?.end();
        } catch (cause) {
          console.warn("WebXR session end failed", cause);
        } finally {
          xrBusy = false;
        }
        return;
      }
      if (!xrSystem) return;
      xrBusy = true;
      try {
        // Called straight from the click handler so the browser still sees a
        // user gesture.
        const session = await xrSystem.requestSession("immersive-vr", {
          optionalFeatures: ["local-floor", "bounded-floor", "hand-tracking"],
        });
        await renderer.xr.setSession(session);
      } catch (cause) {
        console.warn("WebXR session failed", cause);
      } finally {
        xrBusy = false;
      }
    };
    xrToggleRef.current = () => {
      void toggleXr();
    };

    // The headset pose is only valid once the first XR frame has arrived, so
    // placement happens in the animation loop rather than here.
    let xrPlacePending = false;

    /** Stand her on the floor ~1.6 m in front of where the viewer is standing. */
    const placeAvatarForViewer = () => {
      const head = renderer.xr.getCamera();
      const x = Number.isFinite(head.position.x) ? head.position.x : 0;
      const z = Number.isFinite(head.position.z) ? head.position.z : 0;
      // local-floor already puts y = 0 at the floor, so her feet stay level.
      avatarRoot.position.set(x, 0, z - 1.6);
    };

    const onXrSessionStart = () => {
      xrPlacePending = true;
      setInVr(true);
    };

    const onXrSessionEnd = () => {
      xrPlacePending = false;
      avatarRoot.position.set(0, 0, 0);
      if (disposed) return;
      resize();
      camera.position.set(0, targetY, distanceFor(camera.aspect));
      camera.lookAt(0, targetY, 0);
      setInVr(false);
    };

    renderer.xr.addEventListener("sessionstart", onXrSessionStart);
    renderer.xr.addEventListener("sessionend", onXrSessionEnd);

    let dragging = false;
    let downX = 0;
    let downY = 0;
    let moved = 0;

    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();

    const onPointerDown = (event: PointerEvent) => {
      dragging = true;
      downX = event.clientX;
      downY = event.clientY;
      moved = 0;
      renderer.domElement.setPointerCapture(event.pointerId);
    };

    const onPointerMove = (event: PointerEvent) => {
      const rect = renderer.domElement.getBoundingClientRect();
      const nx = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      const ny = ((event.clientY - rect.top) / rect.height) * 2 - 1;

      lookTarget.position.set(
        camera.position.x + nx * 0.45,
        camera.position.y - ny * 0.32,
        camera.position.z - 0.1,
      );

      if (!dragging) return;
      const delta = event.clientX - downX;
      moved += Math.abs(delta) + Math.abs(event.clientY - downY);
      downY = event.clientY;
      downX = event.clientX;
      yaw += delta * 0.006;
    };

    const poke = (event: PointerEvent) => {
      if (!vrm || !headBone) return;
      const now = clock.elapsedTime;
      if (now - lastPoke < 1.2) return;
      lastPoke = now;

      const rect = renderer.domElement.getBoundingClientRect();
      ndc.set(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      );
      raycaster.setFromCamera(ndc, camera);
      const hits = raycaster.intersectObject(vrm.scene, true);
      if (!hits.length) return;

      const point = hits[0].point;
      const headPos = new THREE.Vector3();
      const chestPos = new THREE.Vector3();
      headBone.getWorldPosition(headPos);
      if (chestBone) chestBone.getWorldPosition(chestPos);

      let region = "body";
      if (point.y > headPos.y - 0.14) region = "head";
      else if (chestBone && point.y > chestPos.y + 0.02) region = "chest";
      else if (Math.abs(point.x) > 0.14) region = "arm";

      reactionKind = region;
      reactionUntil = now + 0.9;
      onPokeRef.current?.(region);
    };

    const onPointerUp = (event: PointerEvent) => {
      if (dragging && moved < 6) poke(event);
      dragging = false;
    };

    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      onZoomRef.current?.(event.deltaY > 0 ? -0.1 : 0.1);
    };

    const canvas = renderer.domElement;
    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", onPointerUp);
    canvas.addEventListener("pointercancel", onPointerUp);
    canvas.addEventListener("wheel", onWheel, { passive: false });

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));

    let nextBlink = 2.5;
    let blinkUntil = 0;

    loader
      .loadAsync(url)
      .then((gltf) => {
        if (disposed) return;
        const loaded = gltf.userData.vrm as VRM | undefined;
        if (!loaded) throw new Error("no VRM data in file");
        vrm = loaded;

        VRMUtils.removeUnnecessaryVertices(gltf.scene);
        if (vrm.meta?.metaVersion === "0") VRMUtils.rotateVRM0(vrm);
        vrm.scene.traverse((object) => {
          object.frustumCulled = false;
        });

        avatarRoot.add(vrm.scene);
        vrm.lookAt && (vrm.lookAt.target = lookTarget);

        headBone = vrm.humanoid?.getNormalizedBoneNode("head") ?? null;
        chestBone = vrm.humanoid?.getNormalizedBoneNode("chest") ?? null;
        hipsBone = vrm.humanoid?.getNormalizedBoneNode("hips") ?? null;
        leftArm = vrm.humanoid?.getNormalizedBoneNode("leftUpperArm") ?? null;
        rightArm = vrm.humanoid?.getNormalizedBoneNode("rightUpperArm") ?? null;

        // Relax the A-pose: arms down, not straight out.
        if (leftArm) leftArm.rotation.z = -1.18;
        if (rightArm) rightArm.rotation.z = 1.18;

        // Measure her: head to hips, plus shoulder width.
        const box = new THREE.Box3().setFromObject(vrm.scene);
        const size = new THREE.Vector3();
        box.getSize(size);
        if (size.y > 0.2) {
          fitTop = box.max.y + size.y * 0.04;
          fitBottom = box.min.y + size.y * 0.40;
          fitWidth = Math.max(size.x * 0.95, 0.45);
        }
        targetY = (fitTop + fitBottom) / 2;

        if (!renderer.xr.isPresenting) {
          camera.position.set(0, targetY, distanceFor(camera.aspect));
          camera.lookAt(0, targetY, 0);
          lookTarget.position.copy(camera.position);
        }
        setReady(true);

        renderer.setAnimationLoop(() => {
          if (!vrm || disposed) return;
          const dt = clock.getDelta();
          const t = clock.elapsedTime;
          const gestureEvent = gestureRef.current;
          if (gestureEvent && gestureEvent.seq !== lastGestureSeq.current) {
            lastGestureSeq.current = gestureEvent.seq;
            gestureName = gestureEvent.name;
            gestureUntil = t + (gestureEvent.duration_ms ?? 2600) / 1000;
          }
          const posing = t < gestureUntil;

          if (renderer.xr.isPresenting) {
            if (xrPlacePending) {
              xrPlacePending = false;
              placeAvatarForViewer();
            }
            // The headset drives the camera. Keep her gaze locked on the
            // viewer instead of a stale desktop pointer position.
            lookTarget.position.copy(renderer.xr.getCamera().position);
          } else {
            camera.position.z = distanceFor(camera.aspect) / Math.max(zoomRef.current, 0.3);
            camera.lookAt(0, targetY, 0);
          }

          const reacting = t < reactionUntil;
          const hop = reacting
            ? Math.sin(((reactionUntil - t) / 0.9) * Math.PI) * 0.02
            : 0;

          // Alive: breathing, weight shift, head drift, arm sway.
          if (chestBone) chestBone.rotation.x = Math.sin(t * 1.7) * 0.016;
          if (hipsBone) hipsBone.rotation.z = Math.sin(t * 0.55) * 0.012;
          if (headBone) {
            headBone.rotation.z = Math.sin(t * 0.7) * 0.035;
            headBone.rotation.x = Math.sin(t * 0.5) * 0.02;
          }

          const talking = speechState.playing;
          const listening = stateRef.current === "listening";
          const thinking = stateRef.current === "thinking";
          const gesture = talking ? Math.sin(t * 5.5) * 0.06 : 0;
          if (leftArm) leftArm.rotation.z = -1.18 + Math.sin(t * 1.2) * 0.03 + gesture * 0.5;
          if (rightArm) rightArm.rotation.z = 1.18 - Math.sin(t * 1.2 + 0.6) * 0.03 - gesture;
          // Pose offsets are per-frame additions, so reset non-base axes first.
          // Otherwise think/shy subtract rotation every frame and the arm spins.
          if (leftArm) {
            leftArm.rotation.x = 0;
            leftArm.rotation.y = 0;
          }
          if (rightArm) {
            rightArm.rotation.x = 0;
            rightArm.rotation.y = 0;
          }

          // Listening: lean in a touch and tilt the head, like she is paying
          // attention. Thinking: a slower tilt upward.
          if (headBone) {
            headBone.rotation.x += listening ? -0.06 : thinking ? -0.04 : 0;
            headBone.rotation.z += listening ? 0.05 : 0;
          }
          if (chestBone) chestBone.rotation.x += listening ? 0.03 : 0;

          if (posing) {
            if (gestureName === "wave" && rightArm) {
              rightArm.rotation.z -= 1.7 + Math.sin(t * 8) * 0.18;
            } else if (gestureName === "think" && rightArm && headBone) {
              rightArm.rotation.x -= 0.9;
              headBone.rotation.z += 0.16;
            } else if (gestureName === "shy" && headBone) {
              headBone.rotation.x += 0.18;
              headBone.rotation.z += 0.12;
              if (leftArm) leftArm.rotation.x -= 0.25;
              if (rightArm) rightArm.rotation.x -= 0.25;
            } else if (gestureName === "hips" && leftArm && rightArm) {
              leftArm.rotation.z -= 0.65;
              rightArm.rotation.z += 0.65;
            }
          }

          vrm.scene.position.y = Math.sin(t * 0.9) * 0.004 + hop;
          vrm.scene.rotation.y = yaw + Math.sin(t * 0.4) * 0.03;

          const manager = vrm.expressionManager;
          if (manager) {
            const lips = talking ? Math.min(1, speechState.level * 1.15) : 0;
            manager.setValue("aa", lips);

            if (t > nextBlink && t > blinkUntil) {
              blinkUntil = t + 0.13;
              nextBlink = t + 2.4 + Math.random() * 3.2;
            }
            manager.setValue("blink", t < blinkUntil ? 1 : 0);

            const mood = (emotionRef.current ?? "").toLowerCase();
            const mapped = EMOTIONS[mood] ?? null;
            for (const name of ["happy", "sad", "angry", "relaxed", "surprised"]) {
              manager.setValue(name, name === mapped ? 0.7 : 0);
            }
            if (reacting && reactionKind) {
              manager.setValue(REACTIONS[reactionKind].expression, 0.85);
            } else if (stateRef.current === "thinking" && !mapped) {
              manager.setValue("relaxed", 0.25);
            }
          }

          vrm.update(dt);
          renderer.render(scene, camera);
        });

        if (new URLSearchParams(window.location.search).has("vrmdebug")) {
          (window as unknown as { __xeraVrm?: unknown }).__xeraVrm = {
            render: () => {
              vrm?.update(0.016);
              renderer.render(scene, camera);
            },
          };
        }
      })
      .catch((cause) => {
        console.warn("VRM failed to load", cause);
        onErrorRef.current?.();
      });

    return () => {
      disposed = true;
      xrToggleRef.current = null;
      renderer.xr.removeEventListener("sessionstart", onXrSessionStart);
      renderer.xr.removeEventListener("sessionend", onXrSessionEnd);
      const session = renderer.xr.getSession();
      if (session) void session.end().catch(() => undefined);
      observer.disconnect();
      renderer.setAnimationLoop(null);
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", onPointerUp);
      canvas.removeEventListener("pointercancel", onPointerUp);
      canvas.removeEventListener("wheel", onWheel);
      if (vrm) {
        (VRMUtils as unknown as { deepDispose?: (root: THREE.Object3D) => void }).deepDispose?.(
          vrm.scene,
        );
        avatarRoot.remove(vrm.scene);
      }
      scene.remove(avatarRoot);
      renderer.dispose();
      renderer.domElement.remove();
      vrm = null;
    };
  }, [url]);

  return (
    <div className="vrm-avatar" ref={hostRef} aria-label="Hera avatar">
      {xrSupported ? (
        <button
          type="button"
          className="avatar-xr"
          onClick={() => xrToggleRef.current?.()}
          aria-label={inVr ? "Exit immersive VR" : "Enter immersive VR"}
          title={inVr ? "Exit VR" : "Enter VR"}
        >
          {inVr ? "Exit VR" : "Enter VR"}
        </button>
      ) : null}
      {!ready ? <AvatarLoader /> : null}
    </div>
  );
}
