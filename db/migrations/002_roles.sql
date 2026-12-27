-- One restricted role per service, so that neither runs as the owner of the tables.
-- They cannot log in until a password is set by hand (docs/neon-setup.md): a password
-- must never be in this repository. Roles belong to the whole server, hence the checks.

do $$
begin
  if not exists (select from pg_roles where rolname = 'credit_api') then
    create role credit_api nologin;
  end if;
  if not exists (select from pg_roles where rolname = 'credit_web') then
    create role credit_web nologin;
  end if;
end
$$;

grant usage on schema public to credit_api, credit_web;

-- FastAPI: its own tables, and the address that rate alerts are sent to.
grant select, insert, update, delete
  on simulations, user_preferences, api_keys, rate_alerts
  to credit_api;
grant select ("id", "email") on "user" to credit_api;

-- Next.js: Better Auth's tables only.
grant select, insert, update, delete
  on "user", "session", "account", "verification", "jwks", "rateLimit"
  to credit_web;
