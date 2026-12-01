-- Voiceprints: one speaker embedding per user, used to verify the caller.
--
-- Access is per user only (Row Level Security). The backend calls the REST
-- API with the user's own login token, so it never needs a service-role key.

create table public.voiceprints (
    user_id uuid primary key references auth.users (id) on delete cascade,
    -- 192-dim ECAPA speaker embedding
    embedding real[] not null check (array_length(embedding, 1) = 192),
    display_name text,
    speech_seconds real,     -- speech left after removing pauses
    audio_seconds real,      -- length of the uploaded recording
    -- Which model + preprocessing made this voiceprint. If the pipeline
    -- changes (e.g. a new speech filter), stale voiceprints can be detected
    -- and the user asked to re-enroll.
    pipeline_version text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

comment on table public.voiceprints is
    'Speaker embeddings for caller verification. Biometric data: owner-only access.';

alter table public.voiceprints enable row level security;

create policy "Users can read their own voiceprint"
    on public.voiceprints for select
    to authenticated
    using ((select auth.uid()) = user_id);

create policy "Users can create their own voiceprint"
    on public.voiceprints for insert
    to authenticated
    with check ((select auth.uid()) = user_id);

create policy "Users can update their own voiceprint"
    on public.voiceprints for update
    to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

create policy "Users can delete their own voiceprint"
    on public.voiceprints for delete
    to authenticated
    using ((select auth.uid()) = user_id);

-- Keep updated_at current on re-enrollment
create function public.voiceprints_touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at := now();
    return new;
end;
$$;

create trigger voiceprints_touch_updated_at
    before update on public.voiceprints
    for each row execute function public.voiceprints_touch_updated_at();
