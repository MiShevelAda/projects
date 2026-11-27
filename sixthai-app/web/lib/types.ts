export type Role = 'user' | 'admin';
export interface User {
  id: string | number;
  email: string;
  role: Role;
}

export type CallStatus =
  | 'created'
  | 'uploading'
  | 'queued'
  | 'processing'
  | 'awaiting_counterpart'
  | 'done'
  | 'failed';

export type Step =
  | 'transcribing'
  | 'labelling_speakers'
  | 'reading_voice'
  | 'reading_face'
  | 'finding_moments'
  | 'writing_debrief'
  | 'cutting_clips';

export const STEPS: Step[] = [
  'transcribing',
  'labelling_speakers',
  'reading_voice',
  'reading_face',
  'finding_moments',
  'writing_debrief',
  'cutting_clips',
];

export interface CallSummary {
  id: string;
  title: string;
  created_at: string;
  duration_s: number | null;
  status: CallStatus;
  source_type: string | null;
  moment_count: number | null;
}

export interface Speaker {
  label: string;
  sample_quotes: string[];
  utterance_count: number;
}

export interface CallDetail {
  id: string;
  title: string;
  status: CallStatus;
  step: Step | null;
  progress: number;
  eta_s: number | null;
  error: string | null;
  source_type: string | null;
  duration_s: number | null;
  language: string | null;
  speakers?: Speaker[];
  counterpart: string | null;
}

export type Rating = 'yes' | 'no' | 'unsure';
export type Channel = 'face' | 'voice' | 'body';
export type Confidence = 'high' | 'medium' | 'low';

export interface Turn {
  speaker: string;
  text: string;
}

export interface Moment {
  id: string;
  start_s: number;
  end_s: number;
  quote: string;
  before: Turn | null;
  after: Turn | null;
  clip_url: string | null;
  rating: Rating | null;
  /** Present only when revealed and the moment is a real flagged one. */
  channels?: Channel[];
  confidence?: Confidence;
  cues?: string[];
  said?: string;
  showed?: string;
}

export interface Debrief {
  title: string;
  duration_s: number;
  source_type: string | null;
  quality: { video: 'good' | 'limited' | 'none'; notes: string[] };
  eval_mode: boolean;
  revealed: boolean;
  summary: string;
  point_to_check: { text: string; at_s: number } | null;
  next_questions: string[];
  caveats: string[];
  topics: { topic: string; label: 'Positive' | 'Mixed' | 'Negative' }[];
  moments: Moment[];
}

export interface TranscriptLine {
  index: number;
  speaker: string;
  start_s: number;
  end_s: number;
  text: string;
  moment_id: string | null;
}

export interface Timeline {
  duration_s: number;
  text_sentiment: { t: number; v: number }[];
  nonverbal: { t: number; v: number }[];
  moments: { id: string; t: number }[];
}

export interface Settings {
  retention_days: 7 | 30 | 90;
  language: 'en' | 'de';
}

export interface Consent {
  informed: boolean;
  external_party: boolean;
  terms: boolean;
}

export interface AdminStats {
  users: number;
  calls: number;
  failed_calls: number;
  avg_processing_s_per_media_minute: number | null;
  feedback: {
    rated: number;
    useful_rate_flagged: number | null;
    useful_rate_random: number | null;
    by_confidence: Partial<Record<Confidence, number | null>>;
    by_channel: Partial<Record<Channel, number | null>>;
    n_flagged: number;
    n_random: number;
    bar_met: boolean | null;
  };
}
