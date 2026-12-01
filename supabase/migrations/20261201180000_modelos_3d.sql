-- Modelos 3D de verdade: a foto do produto vira um .glb gerado em segundo plano.
--
-- Fluxo: salvar um desejo com foto coloca o modelo "na fila". Um trabalho no GitHub Actions
-- (.github/workflows/modelos-3d.yml) pega a fila, gera o modelo no TRELLIS (Hugging Face),
-- guarda o arquivo no bucket "models" e marca o desejo como pronto.
-- Sem foto, o app usa a forma desenhada da categoria.

alter table public.wishes
  add column if not exists model_attempts integer not null default 0,
  add column if not exists model_error text,
  add column if not exists model_updated_at timestamptz;

-- ---------- Arquivos dos modelos ----------
-- Público para leitura (o caminho leva o id do desejo, que é um uuid). Só o trabalho de geração grava.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('models', 'models', true, 20971520, array['model/gltf-binary'])
on conflict (id) do update set public = excluded.public, file_size_limit = excluded.file_size_limit, allowed_mime_types = excluded.allowed_mime_types;

-- ---------- Registro de gerações (limite diário por pessoa) ----------
-- Sem políticas: só o trabalho de geração (chave de serviço) lê e grava.
create table if not exists public.model_runs (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  wish_id uuid references public.wishes (id) on delete set null,
  ok boolean not null,
  error text,
  created_at timestamptz not null default now()
);
create index if not exists model_runs_user_idx on public.model_runs (user_id, created_at);
create index if not exists model_runs_wish_idx on public.model_runs (wish_id);
alter table public.model_runs enable row level security;

-- ---------- Foto nova = modelo na fila ----------
create or replace function public.wish_model_queue()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  if tg_op = 'INSERT' or new.image_url is distinct from old.image_url then
    if new.image_url is null then
      -- Sem foto não há o que gerar: fica a forma desenhada (ou o modelo que já veio pronto)
      if new.model_status in ('queued', 'generating') then
        new.model_status := 'ready';
      end if;
    else
      new.model_status := 'queued';
      new.model_url := null;
      new.model_attempts := 0;
      new.model_error := null;
    end if;
    new.model_updated_at := now();
  end if;
  return new;
end;
$$;

drop trigger if exists wish_model_queue on public.wishes;
create trigger wish_model_queue
  before insert or update of image_url on public.wishes
  for each row execute function public.wish_model_queue();

-- ---------- Avisa o GitHub que tem modelo na fila ----------
-- Usa o token guardado no Vault com o nome "github_dispatch_token". Sem token, nada acontece
-- e a fila é lida pelo agendamento do próprio GitHub (a cada 30 minutos).
create or replace function public.wish_model_dispatch()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
declare
  tok text;
begin
  if tg_op = 'INSERT' then
    if not exists (select 1 from novos where model_status = 'queued') then
      return null;
    end if;
  elsif not exists (
    select 1 from novos n join antigos o on o.id = n.id
    where n.model_status = 'queued' and o.model_status is distinct from 'queued'
  ) then
    return null;
  end if;

  select decrypted_secret into tok from vault.decrypted_secrets where name = 'github_dispatch_token' limit 1;
  if tok is null then
    return null;
  end if;

  perform net.http_post(
    url := 'https://api.github.com/repos/berTrapp/wishlist/dispatches',
    headers := jsonb_build_object(
      'Authorization', 'Bearer ' || tok,
      'Accept', 'application/vnd.github+json',
      'X-GitHub-Api-Version', '2022-11-28',
      'User-Agent', 'wishlist-supabase'
    ),
    body := jsonb_build_object('event_type', 'gerar-modelos-3d')
  );
  return null;
end;
$$;

drop trigger if exists wish_model_dispatch_insert on public.wishes;
create trigger wish_model_dispatch_insert
  after insert on public.wishes
  referencing new table as novos
  for each statement execute function public.wish_model_dispatch();

drop trigger if exists wish_model_dispatch_update on public.wishes;
create trigger wish_model_dispatch_update
  after update on public.wishes
  referencing old table as antigos new table as novos
  for each statement execute function public.wish_model_dispatch();

revoke execute on function public.wish_model_queue() from public, anon, authenticated;
revoke execute on function public.wish_model_dispatch() from public, anon, authenticated;

-- Desejos que já existem: os sem foto deixam de esperar um modelo que nunca viria
update public.wishes set model_status = 'ready'
where image_url is null and model_status in ('queued', 'generating');

-- Os com foto e sem arquivo (marcados prontos pela simulação antiga) entram na fila de verdade
update public.wishes set model_status = 'queued', model_attempts = 0, model_updated_at = now()
where image_url is not null and model_url is null;
