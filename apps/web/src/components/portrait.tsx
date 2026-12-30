"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useWorkspace } from "@/components/workspace-context";
import { Button } from "@ui/button";
import { Notice } from "@ui/feedback";
import { TextField } from "@ui/field";
import { FormDialog } from "@ui/form-dialog";
import { useSave } from "@ui/use-save";
import { cropOf, type Crop } from "@/lib/agent-profile";
import { api, unwrap, type Agent } from "@/lib/api/client";
import { catalogueQuery, portraitQuery, workspaceKey } from "@/lib/api/queries";

const MAX_BYTES = 5 * 1024 * 1024;
const VIEW = 224;
export type Picture = { file: File; crop: Crop };

const SIZES = { sm: "size-11 text-base", lg: "size-24 text-3xl" };

/** Decoration next to the name, so screen readers skip it. */
export function Portrait({ id, name, size = "sm" }: { id?: string | null; name: string; size?: keyof typeof SIZES }) {
  const { workspace } = useWorkspace();
  const picture = useQuery({ ...portraitQuery(workspace.id, id ?? ""), enabled: Boolean(id) });
  const shape = `${SIZES[size]} shrink-0 rounded-full`;
  return id && picture.data ? (
    // eslint-disable-next-line @next/next/no-img-element -- private, so the image optimiser can't fetch it
    <img src={picture.data} alt="" className={`${shape} object-cover`} />
  ) : (
    <span aria-hidden className={`${shape} bg-brand-soft text-brand grid place-items-center font-semibold`}>{name.slice(0, 1).toUpperCase() || "?"}</span>
  );
}

function Slider({ label, value, min = 0, max = 1, onChange }: { label: string; value: number; min?: number; max?: number; onChange: (value: number) => void }) {
  return (
    <label className="block text-sm font-medium">
      {label}
      <input type="range" min={min} max={max} step={0.01} value={value} onChange={(e) => onChange(Number(e.target.value))} className="accent-brand mt-1 block h-8 w-full" />
    </label>
  );
}

/** Choose a file and the square to keep. Nothing is uploaded here. */
export function PicturePicker({ jobTitle, onChange }: { jobTitle: string; onChange: (picture?: Picture) => void }) {
  const [source, setSource] = useState<{ file: File; url: string; width: number; height: number }>();
  const [place, setPlace] = useState({ zoom: 1, x: 0.5, y: 0.5 });
  const [problem, setProblem] = useState<string>();
  const drag = useRef<{ x: number; y: number }>(undefined);
  const url = source?.url;
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  function choose(file?: File) {
    setProblem(undefined);
    setSource(undefined);
    onChange(undefined);
    if (!file) return;
    if (file.size > MAX_BYTES) return setProblem("Pictures can be up to 5 MB.");
    const image = new Image();
    image.onload = () => {
      const next = { file, url: image.src, width: image.naturalWidth, height: image.naturalHeight };
      setSource(next);
      setPlace({ zoom: 1, x: 0.5, y: 0.5 });
      onChange({ file, crop: cropOf(next, 1, 0.5, 0.5) });
    };
    image.onerror = () => { URL.revokeObjectURL(image.src); setProblem("Choose a JPEG, PNG or WebP picture."); };
    image.src = URL.createObjectURL(file);
  }
  function move(change: Partial<typeof place>) {
    if (!source) return;
    const next = { ...place, ...change };
    setPlace(next);
    onChange({ file: source.file, crop: cropOf(source, next.zoom, next.x, next.y) });
  }
  const crop = source && cropOf(source, place.zoom, place.x, place.y);
  const shown = crop && VIEW / crop.width;
  return (
    <div className="space-y-4">
      {problem && <Notice tone="error">{problem}</Notice>}
      <TextField label="Picture" type="file" accept="image/jpeg,image/png,image/webp" hint="JPEG, PNG or WebP, up to 5 MB. Location and other hidden details are removed." onChange={(e) => choose(e.target.files?.[0])} />
      {source && crop && shown && (
        <div className="flex flex-wrap items-center gap-6">
          <div
            className="bg-sunken relative shrink-0 cursor-grab touch-none overflow-hidden rounded-full active:cursor-grabbing" style={{ width: VIEW, height: VIEW }}
            onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId); }}
            onPointerUp={() => { drag.current = undefined; }}
            onPointerMove={(e) => {
              if (!drag.current) return;
              const room = { x: shown - VIEW, y: (shown * source.height) / source.width - VIEW };
              const by = (delta: number, space: number) => (space > 0 ? delta / space : 0);
              const clamp = (value: number) => Math.min(1, Math.max(0, value));
              move({ x: clamp(place.x - by(e.clientX - drag.current.x, room.x)), y: clamp(place.y - by(e.clientY - drag.current.y, room.y)) });
              drag.current = { x: e.clientX, y: e.clientY };
            }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- a local file */}
            <img
              src={source.url} alt="How the picture will look" draggable={false} className="absolute max-w-none select-none"
              style={{ width: shown, left: -crop.left * shown, top: (-crop.top * shown * source.height) / source.width }}
            />
          </div>
          <div className="min-w-48 flex-1 space-y-2">
            <Slider label="Zoom" min={1} max={4} value={place.zoom} onChange={(zoom) => move({ zoom })} />
            <Slider label="Left to right" value={place.x} onChange={(x) => move({ x })} />
            <Slider label="Top to bottom" value={place.y} onChange={(y) => move({ y })} />
          </div>
        </div>
      )}
      <DrawPortrait jobTitle={jobTitle} onDrawn={choose} />
    </div>
  );
}

/** Draws a portrait. It is only used if the person keeps it and saves. */
function DrawPortrait({ jobTitle, onDrawn }: { jobTitle: string; onDrawn: (file: File) => void }) {
  const { workspace } = useWorkspace();
  const { data } = useQuery(catalogueQuery(workspace.id));
  const [wishes, setWishes] = useState("");
  const draw = useMutation({
    mutationFn: () => unwrap(api.POST("/v1/workspaces/{workspace_id}/agent-studio/portrait", { params: { path: { workspace_id: workspace.id } }, body: { job_title: jobTitle.trim().slice(0, 120), wishes } })),
    onSuccess: (drawn) => {
      const bytes = Uint8Array.from(atob(drawn.image_base64), (letter) => letter.charCodeAt(0));
      onDrawn(new File([bytes], "portrait.webp", { type: drawn.media_type }));
    },
  });
  if (!data) return null;
  if (data.portrait_generation !== "implemented" && data.portrait_generation !== "simulated") {
    return <p className="text-muted text-sm">Drawing a portrait with AI is awaiting credentials: it needs OpenAI or Google, which an administrator can connect under AI settings.</p>;
  }
  return (
    <div className="bg-sunken space-y-3 rounded-xl p-4">
      <h3 className="flex items-center gap-2 font-semibold"><Sparkles aria-hidden className="text-brand size-4" /> Or let AI draw one</h3>
      {draw.error && <Notice tone="error">{draw.error.message}</Notice>}
      <TextField label="Wishes for the portrait (optional)" value={wishes} onChange={(e) => setWishes(e.target.value)} maxLength={500} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (!draw.isPending) draw.mutate(); } }} hint="It shows an invented person, never a real one." />
      <Button variant="secondary" busy={draw.isPending} onClick={() => draw.mutate()}>{draw.data ? "Draw another" : "Draw a portrait"}</Button>
      <p role="status" className="text-muted text-sm">{draw.isPending ? "Drawing. This can take a minute." : draw.data && (draw.data.simulated ? "Simulated: a test stand-in made this picture, not a real AI service." : `Drawn by ${draw.data.model}. Nothing is stored until you save.`)}</p>
    </div>
  );
}

export function uploadPicture(workspaceId: string, agentId: string, { file, crop }: Picture) {
  const body = new FormData();
  body.set("file", file);
  for (const [key, value] of Object.entries(crop)) body.set(key, String(value));
  return unwrap(api.PUT("/v1/workspaces/{workspace_id}/agents/{agent_id}/portrait", {
    params: { path: { workspace_id: workspaceId, agent_id: agentId } },
    body: { file: "" }, // only satisfies the type: the form below is what gets sent
    bodySerializer: () => body,
  }));
}

export function PictureDialog({ agent, onClose }: { agent: Agent; onClose: () => void }) {
  const { workspace } = useWorkspace();
  const [picture, setPicture] = useState<Picture>();
  const options = { refresh: workspaceKey(workspace.id), onDone: onClose };
  const save = useSave({
    save: async () => {
      if (!picture) throw new Error("Choose a picture first.");
      return uploadPicture(workspace.id, agent.id, picture);
    },
    message: "Picture saved", ...options,
  });
  const remove = useSave({
    save: () => unwrap(api.DELETE("/v1/workspaces/{workspace_id}/agents/{agent_id}/portrait", { params: { path: { workspace_id: workspace.id, agent_id: agent.id } } })),
    message: "Picture removed", ...options,
  });
  return (
    <FormDialog title={`Picture of ${agent.display_name}`} submit="Save picture" saving={{ isPending: save.isPending, error: save.error ?? remove.error }} onSubmit={() => save.mutate()} onClose={onClose}>
      <PicturePicker jobTitle={agent.job_title} onChange={setPicture} />
      {agent.portrait_id && <Button variant="danger" busy={remove.isPending} onClick={() => remove.mutate()}>Remove the current picture</Button>}
    </FormDialog>
  );
}
