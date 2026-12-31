// Stands in for the agent: accepts every payload, keeps it, and lists them on GET.
import { createServer } from "node:http";
import { text } from "node:stream/consumers";

const payloads: unknown[] = [];

createServer((request, response) => {
  void text(request).then((body) => {
    const post = request.method === "POST";
    if (post) payloads.push(JSON.parse(body));
    response.writeHead(200, { "Content-Type": "application/json" });
    const answer = request.url === "/ping" ? { status: "Healthy" } : payloads;
    response.end(JSON.stringify(post ? { accepted: true } : answer));
  });
}).listen(8003, "127.0.0.1");
