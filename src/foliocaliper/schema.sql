CREATE TABLE users(name TEXT PRIMARY KEY,role TEXT NOT NULL CHECK(role IN ('operator','reviewer','admin')),
 salt BLOB NOT NULL,password BLOB NOT NULL,active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1))) STRICT;
CREATE TABLE sessions(digest TEXT PRIMARY KEY,user TEXT NOT NULL REFERENCES users(name),
 csrf TEXT NOT NULL,expires INTEGER NOT NULL) STRICT;
CREATE INDEX sessions_expiry ON sessions(expires);
CREATE TABLE suppliers(id TEXT PRIMARY KEY,name TEXT NOT NULL) STRICT;
CREATE TABLE aliases(key TEXT PRIMARY KEY,supplier TEXT NOT NULL REFERENCES suppliers(id)) STRICT;
CREATE TABLE orders(ref TEXT PRIMARY KEY,supplier TEXT NOT NULL REFERENCES suppliers(id),
 currency TEXT NOT NULL,subtotal INTEGER NOT NULL CHECK(subtotal>=0)) STRICT;
CREATE TABLE docs(id TEXT PRIMARY KEY,sha TEXT UNIQUE NOT NULL,filename TEXT NOT NULL,media TEXT NOT NULL,
 body BLOB NOT NULL,uploader TEXT NOT NULL REFERENCES users(name),
 status TEXT NOT NULL CHECK(status IN ('pending','processing','review','failed','approved','rejected')),
 head INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,lease TEXT,lease_until INTEGER,
 created INTEGER NOT NULL,updated INTEGER NOT NULL,error TEXT) STRICT;
CREATE INDEX doc_state ON docs(status,created);
CREATE TABLE pages(doc TEXT NOT NULL REFERENCES docs(id),number INTEGER NOT NULL,png BLOB NOT NULL,
 geometry TEXT NOT NULL,PRIMARY KEY(doc,number)) STRICT;
CREATE TABLE versions(doc TEXT NOT NULL REFERENCES docs(id),revision INTEGER NOT NULL,author TEXT NOT NULL,
 fields TEXT NOT NULL,ambiguous TEXT NOT NULL,created INTEGER NOT NULL,note TEXT NOT NULL,
 PRIMARY KEY(doc,revision)) STRICT;
CREATE TABLE accepted(doc TEXT UNIQUE NOT NULL REFERENCES docs(id),kind TEXT NOT NULL,
 supplier TEXT NOT NULL REFERENCES suppliers(id),reference TEXT NOT NULL,
 PRIMARY KEY(kind,supplier,reference)) STRICT;
CREATE TABLE events(seq INTEGER PRIMARY KEY,doc TEXT NOT NULL REFERENCES docs(id),at INTEGER NOT NULL,
 actor TEXT NOT NULL,kind TEXT NOT NULL,details TEXT NOT NULL) STRICT;
