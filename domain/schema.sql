CREATE TABLE caption_events(
  code TEXT PRIMARY KEY, name TEXT NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','published','closed')),
  version INTEGER NOT NULL DEFAULT 1, CHECK(ends>starts)
);
CREATE TABLE caption_zones(
  event TEXT NOT NULL REFERENCES caption_events(code), code TEXT NOT NULL,
  label TEXT NOT NULL, accessible_route TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'ready' CHECK(state IN ('ready','blocked')),
  PRIMARY KEY(event,code)
);
CREATE TABLE caption_sessions(
  code TEXT PRIMARY KEY, event TEXT NOT NULL REFERENCES caption_events(code), zone TEXT NOT NULL,
  starts INTEGER NOT NULL, ends INTEGER NOT NULL, channel TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'ready' CHECK(state IN ('ready','moved','cancelled')),
  version INTEGER NOT NULL DEFAULT 1, CHECK(ends>starts),
  FOREIGN KEY(event,zone) REFERENCES caption_zones(event,code)
);
CREATE INDEX caption_session_event ON caption_sessions(event,starts,code);
CREATE TABLE caption_groups(
  code TEXT PRIMARY KEY, label TEXT NOT NULL, members INTEGER NOT NULL CHECK(members BETWEEN 1 AND 40),
  consent INTEGER NOT NULL CHECK(consent IN (0,1)), version INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE group_needs(
  group_code TEXT NOT NULL REFERENCES caption_groups(code), language TEXT NOT NULL,
  mode TEXT NOT NULL CHECK(mode IN ('display','loop')),
  PRIMARY KEY(group_code,language,mode)
);
CREATE TABLE caption_devices(
  code TEXT PRIMARY KEY, model TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('display','loop')),
  zone TEXT NOT NULL, event TEXT NOT NULL REFERENCES caption_events(code), charge INTEGER NOT NULL CHECK(charge BETWEEN 0 AND 100),
  state TEXT NOT NULL DEFAULT 'ready' CHECK(state IN ('ready','charging','maintenance','retired')),
  version INTEGER NOT NULL DEFAULT 1, FOREIGN KEY(event,zone) REFERENCES caption_zones(event,code)
);
CREATE TABLE device_languages(
  device TEXT NOT NULL REFERENCES caption_devices(code), language TEXT NOT NULL,
  PRIMARY KEY(device,language)
);
CREATE TABLE device_observations(
  event TEXT NOT NULL REFERENCES caption_events(code), line TEXT NOT NULL, mode TEXT NOT NULL,
  used INTEGER NOT NULL CHECK(used IN (0,1)), observed_ref TEXT PRIMARY KEY
);
CREATE TABLE caption_requests(
  code TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES caption_sessions(code),
  group_code TEXT NOT NULL REFERENCES caption_groups(code), asked INTEGER NOT NULL,
  needed INTEGER NOT NULL CHECK(needed BETWEEN 1 AND 40), priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 3),
  language TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('display','loop')),
  state TEXT NOT NULL DEFAULT 'waiting' CHECK(state IN ('waiting','reserved','collected','returned','withdrawn')),
  UNIQUE(session,group_code), FOREIGN KEY(group_code,language,mode) REFERENCES group_needs(group_code,language,mode)
);
CREATE INDEX caption_wait_order ON caption_requests(session,state,asked,code);
CREATE TABLE ranking_offers(
  offer TEXT PRIMARY KEY, request TEXT NOT NULL REFERENCES caption_requests(code),
  snapshot TEXT NOT NULL, result TEXT NOT NULL
);
CREATE TABLE loan_reservations(
  code TEXT PRIMARY KEY, request TEXT NOT NULL REFERENCES caption_requests(code),
  device TEXT NOT NULL REFERENCES caption_devices(code), offer TEXT NOT NULL REFERENCES ranking_offers(offer),
  state TEXT NOT NULL DEFAULT 'reserved' CHECK(state IN ('reserved','collected','returned','cancelled')),
  lease_starts INTEGER NOT NULL, lease_ends INTEGER NOT NULL CHECK(lease_ends>lease_starts), signature TEXT NOT NULL UNIQUE
);
CREATE INDEX device_active_loans ON loan_reservations(device,state,lease_starts,lease_ends);
CREATE TABLE loan_visits(
  reference TEXT PRIMARY KEY, reservation TEXT NOT NULL REFERENCES loan_reservations(code),
  kind TEXT NOT NULL CHECK(kind IN ('collect','return','cancel')), at INTEGER NOT NULL,
  locker TEXT NOT NULL, confirmed_device TEXT NOT NULL,
  UNIQUE(reservation,kind)
);
CREATE TABLE caption_desk_events(
  id INTEGER PRIMARY KEY, subject TEXT NOT NULL, transition TEXT NOT NULL,
  detail TEXT NOT NULL
);
