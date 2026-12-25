export type StoryStatus =
  | 'IDEA'
  | 'SHORTLISTED'
  | 'RESEARCHING'
  | 'SCRIPTING'
  | 'RECORDING'
  | 'ASSEMBLY'
  | 'EDITING'
  | 'READY'
  | 'PUBLISHED'
  | 'ARCHIVED'
  | 'KILLED';

export interface Story {
  slug: string;
  title: string;
  series: string;
  status: StoryStatus;
  priority: number;
  platforms: string[];
  owner: string;
  gates: Record<string, boolean>;
  confidential?: boolean;
  killed_reason?: string | null;
  created_at: string;
  updated_at: string;
}

export interface StoryCreateInput {
  slug: string;
  title: string;
  series?: string;
  status?: StoryStatus;
  priority?: number;
  platforms?: string[];
  owner?: string;
  gates?: Record<string, boolean>;
  confidential?: boolean;
}

export type StoryPatch = Partial<
  Pick<
    Story,
    'title' | 'series' | 'priority' | 'platforms' | 'owner' | 'gates' | 'confidential'
  >
>;

export interface ScriptBeat {
  name: string;
  text: string;
}

export interface Script {
  platform: string;
  language: string;
  hook: string;
  beats: ScriptBeat[];
  text: string;
  word_count: number;
  est_duration: number;
  based_on: string | null;
}

export interface ScriptVersion {
  version: string;
  script: Script;
}

export interface ScriptCreateInput {
  platform: string;
  language?: string;
  hook?: string;
  beats?: ScriptBeat[];
  text: string;
  based_on?: string | null;
  word_count?: number;
  est_duration?: number;
}

export type DiffKind = 'add' | 'remove' | 'equal' | 'meta';

export interface DiffLine {
  kind: DiffKind;
  text: string;
}

export interface ScriptDiff {
  a: string;
  b: string;
  unified: string;
  lines: DiffLine[];
}

export type SourceType = 'primary' | 'secondary' | 'discovery';

export interface Source {
  url: string;
  publisher: string;
  published_at: string | null;
  type: SourceType;
  verified: boolean;
  notes: string | null;
}

export interface SourcesPayload {
  sources: Source[];
  facts: string;
}

export type AssetState = 'local' | 'warm' | 'cold' | 'missing' | 'corrupt' | string;

export interface StorageEntry {
  sha256: string;
  path: string;
  state: AssetState;
  size: number;
  local_exists: boolean;
  local_hash_matches: boolean | null;
  changed: boolean;
  missing_local: boolean;
  pinned: boolean;
  locked_by: string | null;
}

export interface StorageSummary {
  entries: number;
  local_only: number;
  warm: number;
  cold: number;
  missing: number;
  corrupt: number;
  changed: number;
  missing_local: number;
  disk_usage_bytes: number;
  cache_usage_bytes: number;
  unpushed_commits: number;
  dirty_files: number;
}

export interface StorageStatus {
  entries: StorageEntry[];
  summary: StorageSummary;
}

export type StorageAction = 'push' | 'pull' | 'offload' | 'pin' | 'unpin' | 'lock' | 'unlock';

export type JobState = 'open' | 'claimed' | 'done' | 'failed';

export interface JobInput {
  kind: 'text' | 'blob';
  ref: string;
  name?: string;
  path?: string;
}

export interface JobClaim {
  runner: string;
  at: string;
}

export interface Job {
  id: string;
  schema: 'job.v1';
  type: string;
  story: string | null;
  inputs: JobInput[];
  prompt: string | null;
  params: Record<string, unknown>;
  output_schema: string;
  constraints: Record<string, unknown>;
  created_at: string;
  status: JobState;
  claim: JobClaim | null;
  error?: string | null;
}

export interface JobResultReview {
  status: 'accepted' | 'rejected' | 'rejected:schema';
  reason?: string | null;
  errors?: string[];
  reviewed_at: string;
  accepted_path?: string | null;
}

export interface JobResult {
  job_id: string;
  schema: 'result.v1';
  runner: string;
  model: string;
  produced_at: string;
  output: unknown;
  artifacts: { sha256: string; path: string; ai_generated: boolean }[];
  cost: { npr: number };
  notes?: string | null;
  claims?: ResultClaim[];
  review?: JobResultReview;
}

export interface ResultClaim {
  id: string;
  text: string;
  status: 'unverified' | 'verified';
  verified_at?: string | null;
}

export interface JobDetail {
  job: Job;
  result: JobResult | null;
  diff: ScriptDiff | null;
}

export interface JobCreateInput {
  type: string;
  story?: string | null;
  prompt?: string | null;
  params?: Record<string, unknown>;
  output_schema?: string | null;
}

export interface TranscriptSegment {
  id?: string;
  start: number;
  end: number;
  text: string;
  speaker?: string | null;
  corrected?: boolean;
}

export interface TranscriptDoc {
  language?: string;
  segments: TranscriptSegment[];
}

export interface ShotlistDoc {
  shots: Record<string, unknown>[];
}

export interface EditPlanClip {
  id: string;
  segment_id: string;
  shot_id: string | null;
  source: string | null;
  status: 'ready' | 'missing';
  kind?: 'own' | 'library' | 'stock' | 'ai' | null;
  src_in: number;
  src_out: number;
  rec_in: number;
  rec_out: number;
  duration_frames: number;
  description: string;
}

export interface EditPlan {
  schema: 'edit_plan.v1';
  story: string | null;
  fps: number;
  out_exclusive: boolean;
  narration: string | null;
  total_frames: number;
  duration_seconds: number;
  created_at: string;
  missing_count: number;
  clips: EditPlanClip[];
}

export interface AssemblyMissingShot {
  segment_id: string | null;
  shot_id: string | null;
  rec_in: number;
  rec_out: number;
  duration_frames: number;
  reason: string;
  text: string;
}

export interface AssemblyOutputsFlags {
  edit_plan: boolean;
  edl: boolean;
  srt: boolean;
  missing_shots: boolean;
  preview: boolean;
}

export interface AssemblyState {
  slug: string;
  transcript_version: string | null;
  transcript: TranscriptDoc | null;
  shotlist_version: string | null;
  shotlist: ShotlistDoc | null;
  edit_plan_version: string | null;
  edit_plan: EditPlan | null;
  missing_shots: AssemblyMissingShot[];
  outputs: AssemblyOutputsFlags;
  preview_available: boolean;
  fps_options: number[];
}

export interface AssemblyBuildOutputs {
  version: string;
  edit_plan: string | null;
  edl: string | null;
  srt: string | null;
  missing_shots: string | null;
  preview: string | null;
  preview_status: string;
  preview_error: string | null;
  preview_width: number | null;
  preview_height: number | null;
  preview_frames: number | null;
  preview_expected_frames: number | null;
  preview_frame_check: string | null;
  preview_audio: boolean;
  preview_audio_verified: boolean;
}

export interface AssemblyBuildResponse {
  slug: string;
  version: string;
  edit_plan: EditPlan;
  missing_shots: AssemblyMissingShot[];
  outputs: AssemblyBuildOutputs;
  preview_available: boolean;
  transcript_version: string | null;
  shotlist_version: string | null;
}

export interface AssemblyBuildPayload {
  fps?: number;
  narration_path?: string | null;
  transcript?: TranscriptDoc;
  shotlist?: ShotlistDoc;
  assets?: Record<string, unknown>[];
  strict_media?: boolean;
  render_preview?: boolean;
  preview_width?: number;
  preview_height?: number;
}
