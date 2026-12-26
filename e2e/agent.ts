// Stands in for the agent's service: keeps the calls it gets and lists them on GET.
import { createServer } from "node:http";
import { text } from "node:stream/consumers";

const calls: string[] = [];

createServer((request, response) => {
  void text(request).then((body) => {
    const post = request.method === "POST";
    if (post) calls.push(`${request.url ?? ""} ${body}`);
    response.writeHead(post ? 202 : 200, {
      "Content-Type": "application/json",
    });
    response.end(JSON.stringify(post ? { status: "accepted" } : calls));
  });
}).listen(8003, "127.0.0.1");
