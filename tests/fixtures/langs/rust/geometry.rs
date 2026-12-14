//! Shapes and measurements for the fixture crate.

use std::collections::HashMap;
use std::fmt::{self, Display as Show};
use crate::units::*;
use serde;

/// Largest side length accepted.
pub const MAX_SIDE: u32 = 1_000;
static LABEL: &str = "geometry";
pub type Scale = f64;

/// A point on the plane.
#[derive(Debug, Clone)]
pub struct Point {
    pub x: f64,
    pub y: f64,
}

pub struct Meters(pub f64);

pub enum Shape {
    Circle(f64),
    Square(f64),
}

union Bits {
    whole: u32,
    halves: [u16; 2],
}

#[cfg(unix)]
fn platform_name() -> &'static str {
    "unix"
}

#[cfg(not(unix))]
fn platform_name() -> &'static str {
    "other"
}

impl Point {
    /// Builds a point.
    pub fn new(x: f64, y: f64) -> Self {
        Point { x, y }
    }

    // Plain comment, not a doc.
    pub fn norm(&self) -> f64 {
        (self.x * self.x + self.y * self.y).sqrt()
    }
}

impl Display for Point {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "({}, {})", self.x, self.y)
    }
}

impl fmt::Debug for Meters {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}m", self.0)
    }
}

impl<T: Into<f64>> From<T> for Meters
where
    T: Copy,
{
    fn from(v: T) -> Self {
        Meters(v.into())
    }
}

/// Anything with an area.
pub trait Area {
    const SIDES: u32;
    type Unit;
    fn area(&self) -> f64;
    fn describe(&self) -> String {
        format!("{}", self.area())
    }
}

pub mod grid {
    pub const CELLS: usize = 64;

    pub struct Cell;

    impl Cell {
        pub fn index(&self) -> usize {
            0
        }
    }

    mod inner {
        pub fn helper() {}
    }
}

mod tests;

macro_rules! square {
    ($e:expr) => {
        $e * $e
    };
}

extern "C" {
    fn c_area(side: f64) -> f64;
}

pub(crate) async unsafe fn load_all(names: HashMap<String, u32>) {
    let _ = names;
}
