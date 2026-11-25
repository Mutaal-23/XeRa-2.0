import { useEffect, useRef } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import type { AvatarState } from "../lib/events";

interface Props {
  state: AvatarState;
  emotion: string | null;
  url: string;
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

export function VrmAvatar({ state, emotion, url, onError }: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const stateRef = useRef(state);
  const emotionRef = useRef(emotion);
  const onErrorRef = useRef(onError);
  stateRef.current = state;
  emotionRef.current = emotion;
  onErrorRef.current = onError;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;

    let disposed = false;
    let vrm: VRM | null = null;
    const clock = new THREE.Clock();

    const renderer = new THREE.WebGLRenderer({
      alpha: true,
      antialias: true,
      preserveDrawingBuffer: true,
    });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.setSize(host.clientWidth, host.clientHeight);
    renderer.domElement.style.display = "block";
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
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

    const resize = () => {
      const w = Math.max(host.clientWidth, 1);
      const h = Math.max(host.clientHeight, 1);
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(host);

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

        scene.add(vrm.scene);
        vrm.lookAt && (vrm.lookAt.target = lookTarget);

        const head = vrm.humanoid?.getNormalizedBoneNode("head");
        const at = new THREE.Vector3(0, 1.4, 0);
        if (head) head.getWorldPosition(at);

        camera.position.set(0, at.y + 0.02, 1.15);
        camera.lookAt(0, at.y - 0.06, 0);
        lookTarget.position.copy(camera.position);

        renderer.setAnimationLoop(() => {
          if (!vrm || disposed) return;
          const dt = clock.getDelta();
          const t = clock.elapsedTime;
          vrm.scene.rotation.y = Math.sin(t * 0.4) * 0.035;
          vrm.scene.position.y = Math.sin(t * 0.9) * 0.004;

          const manager = vrm.expressionManager;
          if (manager) {
            const speaking = stateRef.current === "speaking";
            const lips = speaking ? 0.3 + 0.45 * (0.5 + 0.5 * Math.sin(t * 13)) : 0;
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
            if (stateRef.current === "thinking" && !mapped) manager.setValue("relaxed", 0.25);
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
      observer.disconnect();
      renderer.setAnimationLoop(null);
      if (vrm) {
        (VRMUtils as unknown as { deepDispose?: (root: THREE.Object3D) => void }).deepDispose?.(
          vrm.scene,
        );
        scene.remove(vrm.scene);
      }
      renderer.dispose();
      renderer.domElement.remove();
      vrm = null;
    };
  }, [url]);

  return <div className="vrm-avatar" ref={hostRef} aria-label="Hera avatar" />;
}
