-- Initial Neon schema. Better Auth's tables come first: application rows reference "user".

-- ── Better Auth 1.7.32 (magicLink, jwt, database rate limit, uuid ids) ────────
-- Generated with getMigrations() from better-auth/db/migration. The camelCase names are
-- the library's. Upgrading better-auth can need a new migration here.

create table "user" (
  "id" uuid default gen_random_uuid() not null primary key,
  "name" text not null,
  "email" text not null unique,
  "emailVerified" boolean not null,
  "image" text,
  "createdAt" timestamptz default current_timestamp not null,
  "updatedAt" timestamptz default current_timestamp not null
);

create table "session" (
  "id" uuid default gen_random_uuid() not null primary key,
  "expiresAt" timestamptz not null,
  "token" text not null unique,
  "createdAt" timestamptz default current_timestamp not null,
  "updatedAt" timestamptz not null,
  "ipAddress" text,
  "userAgent" text,
  "userId" uuid not null references "user" ("id") on delete cascade
);

create table "account" (
  "id" uuid default gen_random_uuid() not null primary key,
  "accountId" text not null,
  "providerId" text not null,
  "userId" uuid not null references "user" ("id") on delete cascade,
  "accessToken" text,
  "refreshToken" text,
  "idToken" text,
  "accessTokenExpiresAt" timestamptz,
  "refreshTokenExpiresAt" timestamptz,
  "scope" text,
  "password" text,
  "createdAt" timestamptz default current_timestamp not null,
  "updatedAt" timestamptz not null
);

create table "verification" (
  "id" uuid default gen_random_uuid() not null primary key,
  "identifier" text not null,
  "value" text not null,
  "expiresAt" timestamptz not null,
  "createdAt" timestamptz default current_timestamp not null,
  "updatedAt" timestamptz default current_timestamp not null
);

create table "jwks" (
  "id" uuid default gen_random_uuid() not null primary key,
  "publicKey" text not null,
  "privateKey" text not null,
  "createdAt" timestamptz not null,
  "expiresAt" timestamptz,
  "alg" text,
  "crv" text
);

create table "rateLimit" (
  "id" uuid default gen_random_uuid() not null primary key,
  "key" text not null unique,
  "count" integer not null,
  "lastRequest" bigint not null
);

create index "session_userId_idx" on "session" ("userId");
create index "account_userId_idx" on "account" ("userId");
create index "verification_identifier_idx" on "verification" ("identifier");

-- ── Application tables: the end state of supabase/migrations 001 to 009 ───────
-- No row level security: only the API reaches these tables, and it filters by user_id.

create table simulations (
  id                     uuid primary key default gen_random_uuid(),
  user_id                uuid not null references "user" ("id") on delete cascade,
  created_at             timestamptz default now(),
  inputs                 jsonb not null,
  result                 jsonb not null,
  schedule               jsonb,
  name                   text,
  tags                   text[] not null default '{}',
  share_token            text,
  share_token_expires_at timestamptz
);

create index simulations_user_id_idx on simulations (user_id);
create unique index simulations_share_token_idx
  on simulations (share_token)
  where share_token is not null;

create table user_preferences (
  user_id                         uuid primary key references "user" ("id") on delete cascade,
  default_country                 text not null default 'BE',
  default_optimization_preference text not null default 'balanced',
  currency_display                text not null default 'symbol',
  updated_at                      timestamptz default now()
);

create table api_keys (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references "user" ("id") on delete cascade,
  name         text not null,
  key_hash     text not null unique,
  key_prefix   text not null,
  created_at   timestamptz default now(),
  last_used_at timestamptz
);

create index api_keys_user_id_idx on api_keys (user_id);

create table rate_alerts (
  id               uuid primary key default gen_random_uuid(),
  user_id          uuid not null references "user" ("id") on delete cascade,
  country          text not null,
  target_rate      text not null,  -- decimal fraction, e.g. "0.035"
  active           boolean not null default true,
  created_at       timestamptz default now(),
  last_notified_at timestamptz,
  constraint rate_alerts_target_rate_valid check (
    target_rate ~ '^[0-9]+(\.[0-9]+)?$'
    and target_rate::numeric > 0
    and target_rate::numeric < 1
  )
);

create index rate_alerts_user_id_idx on rate_alerts (user_id);
