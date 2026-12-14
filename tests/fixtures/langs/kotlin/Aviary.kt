package org.sample.aviary

import kotlin.math.max
import org.sample.util.*
import org.sample.log.Logger as Log

/** A cage with a fixed number of perches. */
@Suppress("unused")
class Cage<T : Bird>(val perches: Int) : Enclosure(), Cleanable {
    val count = 0

    /** Adds a bird if there is room. */
    fun add(bird: T): Boolean {
        return perches > count
    }

    fun add(birds: List<T>): Boolean = birds.all { add(it) }

    constructor(name: String) : this(4) {
        Log.info(name)
    }

    inner class Door {
        fun open() {}
    }

    companion object {
        const val DEFAULT_PERCHES = 6
        fun empty(): Cage<Bird> = Cage(DEFAULT_PERCHES)
    }

    override fun clean() {}
}

object Registry {
    fun all(): List<String> = listOf()
}

interface Cleanable {
    fun clean()
}

enum class Song {
    TRILL, CHIRP;

    fun loud(): Boolean = this == TRILL
}

data class Bird(val name: String)

sealed class Enclosure {
    companion object Factory {
        fun make(): Enclosure? = null
    }
}

typealias Flock = List<Bird>

fun Bird.greet(): String = "hello $name"

const val MAX_BIRDS = 40

fun maxPerches(a: Int, b: Int) = max(a, b)
