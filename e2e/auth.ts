// Stands in for Supabase Auth: signs handlers in with a key of its own.
import { generateKeyPairSync, sign } from "node:crypto";
import { createServer } from "node:http";
import { json } from "node:stream/consumers";

const HOUR = 3600;
const { privateKey, publicKey } = generateKeyPairSync("ec", {
  namedCurve: "P-256",
});
const HEADER = { alg: "ES256", kid: "stand-in", typ: "JWT" };
const KEYS = {
  keys: [{ ...publicKey.export({ format: "jwk" }), kid: "stand-in" }],
};

function encoded(value: object): string {
  return Buffer.from(JSON.stringify(value)).toString("base64url");
}

function token(email: string): string {
  const expires = Math.floor(Date.now() / 1000) + HOUR;
  const claims = { sub: email, email, aud: "authenticated", exp: expires };
  const signed = `${encoded(HEADER)}.${encoded(claims)}`;
  const signature = sign("sha256", Buffer.from(signed), {
    key: privateKey,
    dsaEncoding: "ieee-p1363",
  });
  return `${signed}.${signature.toString("base64url")}`;
}

function session(email: string): object {
  return {
    access_token: token(email),
    refresh_token: "stand-in",
    token_type: "bearer",
    expires_in: HOUR,
    user: { id: email, email, aud: "authenticated" },
  };
}

interface Login {
  email: string;
  password: string;
}

createServer((request, response) => {
  const answer = (status: number, body: object) => {
    response.writeHead(status, {
      "Content-Type": "application/json",
      "Access-Control-Allow-Origin": "http://localhost:5180",
      "Access-Control-Allow-Headers":
        request.headers["access-control-request-headers"] ?? "*",
    });
    response.end(JSON.stringify(body));
  };
  const signsIn =
    request.method === "POST" && request.url?.startsWith("/auth/v1/token");
  if (!signsIn) {
    answer(200, KEYS);
    return;
  }
  void json(request).then((body) => {
    const { email, password } = body as Login;
    if (password === "stand-in") answer(200, session(email));
    else
      answer(400, { error_code: "invalid_credentials", msg: "Invalid login" });
  });
}).listen(8004, "127.0.0.1");
