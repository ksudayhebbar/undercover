// Stands in for the judge: gives every explanation a B for the wrong section.
import { createServer } from "node:http";

const ANSWER = {
  model: "stand-in",
  usage: { input_tokens: 100, output_tokens: 3, cost: 0.00002 },
  answers: {
    grade: {
      type: "score",
      score: 1.9,
      probabilities: { "0": 0.05, "1": 0.15, "2": 0.7, "3": 0.1 },
    },
    same_grounds: { type: "noul", noul: 0.9 },
    same_section: { type: "noul", noul: 0.1 },
  },
};

createServer((_request, response) => {
  response.writeHead(200, { "Content-Type": "application/json" });
  response.end(JSON.stringify(ANSWER));
}).listen(8005, "127.0.0.1");
