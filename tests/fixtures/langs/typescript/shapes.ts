import { Vec, scale as scaleVec } from "./vec";
import * as colors from "./colors";
import Canvas from "canvas-lib";
import "./polyfill";
const fs = require("fs");

/** Largest side any shape may have. */
export const MAX_SIDE = 100;
const DEFAULT_FILL = "none";
let counter = 0;

/** Area of a square. */
export function squareArea(side: number): number {
  return side * side;
}

export const perimeter = (sides: number[]): number =>
  sides.reduce((a, b) => a + b, 0);

const nextId = function (): number {
  return ++counter;
};

export interface Shape {
  readonly id: number;
  area(): number;
  label?(): string;
}

export type ShapeKind = "circle" | "square";

export enum Unit { Px, Em }

@Registered("shape")
export abstract class Base implements Shape {
  readonly id = nextId();
  abstract area(): number;
  /** Text shown in tooltips. */
  label(): string {
    return `shape ${this.id}`;
  }
}

export default class Circle extends Base {
  constructor(private r: number) {
    super();
  }
  area(): number {
    return Math.PI * this.r * this.r;
  }
  get radius(): number {
    return this.r;
  }
  set radius(v: number) {
    this.r = v;
  }
  grow = (by: number): void => {
    this.r += by;
  };
  @Logged()
  describe(): string {
    return "circle";
  }
  ["computed"](): void {}
}

export namespace Geometry.Units {
  export const scale = (v: number) => v * 2;
  export function toPx(v: number): number {
    return v;
  }
}

namespace Internal {
  export const seed = 7;
}

declare module "canvas-lib" {
  export function draw(s: Shape): void;
}

declare global {
  interface Window { shapes: Shape[] }
}

function parse(text: string): Shape;
function parse(text: string, strict: boolean): Shape;
function parse(text: string, strict?: boolean): Shape {
  return new Circle(1);
}

export const first = 1, second = 2;
export { parse as parseShape };
