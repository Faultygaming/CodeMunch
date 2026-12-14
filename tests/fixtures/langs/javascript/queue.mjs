import { EventEmitter } from "node:events";
const path = require("node:path");

export const QUEUE_LIMIT = 50;

/** Simple job queue. */
export class Queue extends EventEmitter {
  #items = [];
  static create = () => new Queue();
  push(job) {
    this.#items.push(job);
    this.emit("push", job);
  }
  #drain() {
    this.#items.length = 0;
  }
}

export function* drainAll(queue) {
  yield* queue;
}

export const later = async (fn) => setTimeout(fn, 0);

var legacy = function () {
  return path.sep;
};

module.exports.helper = function () {};
