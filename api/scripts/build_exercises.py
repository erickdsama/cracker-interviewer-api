"""Builds app/exercises/coding.json from the reference solutions below.

Expected outputs are computed by running each reference solution, so tests can't drift from it.
All statements are original text written for Cracker (no third-party problem text).
Run: uv run python scripts/build_exercises.py
"""

import copy
import inspect
import json
import textwrap
from pathlib import Path

EX = []


def exercise(**meta):
    def wrap(fn):
        EX.append((meta, fn))
        return fn

    return wrap


# ---------------- easy ----------------


@exercise(
    slug="pair-with-sum",
    difficulty="easy",
    topics=["Array", "Hash Table"],
    title={"es": "Par que suma el objetivo", "en": "Pair with target sum"},
    statement={
        "es": "Recibes una lista de enteros `nums` y un entero `target`. Devuelve los índices `[i, j]` (con `i < j`) de los dos números que suman `target`. Siempre hay exactamente una respuesta.",
        "en": "You get a list of integers `nums` and an integer `target`. Return the indices `[i, j]` (with `i < j`) of the two numbers that add up to `target`. There is always exactly one answer.",
    },
    signature={"name": "pairWithSum", "params": [{"name": "nums", "type": "int[]"}, {"name": "target", "type": "int"}], "returns": "int[]"},
    follow_ups={"es": ["¿Y si la lista viene ordenada?", "¿Qué cambia si hay muchas consultas sobre la misma lista?"], "en": ["What if the list is sorted?", "What changes with many queries on the same list?"]},
    cases=[([2, 7, 11, 15], 9), ([3, 2, 4], 6), ([5, 5], 10), ([-3, 4, 3, 90], 0), ([1, 8, 2, 9, 4], 13), ([0, 4, 3, 0], 0)],
    visible=3,
)
def pair_with_sum(nums, target):
    seen = {}
    for i, n in enumerate(nums):
        if target - n in seen:
            return [seen[target - n], i]
        seen[n] = i
    return []


@exercise(
    slug="balanced-brackets",
    difficulty="easy",
    topics=["String", "Stack"],
    title={"es": "Paréntesis balanceados", "en": "Balanced brackets"},
    statement={
        "es": "Dada una cadena con los caracteres `()[]{}`, devuelve `true` si cada apertura se cierra con el mismo tipo y en el orden correcto.",
        "en": "Given a string with the characters `()[]{}`, return `true` if every opening bracket is closed by the same type, in the right order.",
    },
    signature={"name": "isBalanced", "params": [{"name": "s", "type": "string"}], "returns": "bool"},
    follow_ups={"es": ["¿Cómo lo harías si solo hubiera un tipo de paréntesis?"], "en": ["How would you do it with a single bracket type?"]},
    cases=[("()[]{}",), ("([)]",), ("{[]}",), ("",), ("((",), ("}{",), ("([]{()})",)],
    visible=3,
)
def is_balanced(s):
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for c in s:
        if c in "([{":
            stack.append(c)
        elif not stack or stack.pop() != pairs[c]:
            return False
    return not stack


@exercise(
    slug="best-trade",
    difficulty="easy",
    topics=["Array", "Dynamic Programming"],
    title={"es": "La mejor operación", "en": "Best single trade"},
    statement={
        "es": "`prices[i]` es el precio de una acción el día `i`. Puedes comprar una vez y vender una vez después. Devuelve la mayor ganancia posible, o `0` si no hay ganancia.",
        "en": "`prices[i]` is a stock's price on day `i`. You may buy once and sell once later. Return the largest possible profit, or `0` if no profit is possible.",
    },
    signature={"name": "bestTrade", "params": [{"name": "prices", "type": "int[]"}], "returns": "int"},
    follow_ups={"es": ["¿Y si puedes hacer varias operaciones?"], "en": ["What if you can trade multiple times?"]},
    cases=[([7, 1, 5, 3, 6, 4],), ([7, 6, 4, 3, 1],), ([2, 4, 1],), ([1],), ([3, 3, 5, 0, 0, 3, 1, 4],)],
    visible=3,
)
def best_trade(prices):
    low, best = float("inf"), 0
    for p in prices:
        low = min(low, p)
        best = max(best, p - low)
    return best


@exercise(
    slug="mirror-words",
    difficulty="easy",
    topics=["String", "Two Pointers"],
    title={"es": "¿Se lee igual al revés?", "en": "Reads the same backwards"},
    statement={
        "es": "Devuelve `true` si la frase se lee igual al derecho y al revés, ignorando mayúsculas y cualquier carácter que no sea letra o número.",
        "en": "Return `true` if the phrase reads the same forwards and backwards, ignoring case and any character that is not a letter or digit.",
    },
    signature={"name": "isMirror", "params": [{"name": "s", "type": "string"}], "returns": "bool"},
    follow_ups={"es": ["¿Puedes hacerlo sin crear una cadena nueva?"], "en": ["Can you do it without building a new string?"]},
    cases=[("Anita lava la tina",), ("race a car",), ("",), ("No 'x' in Nixon",), ("ab",)],
    visible=3,
)
def is_mirror(s):
    t = [c.lower() for c in s if c.isalnum()]
    return t == t[::-1]


# ---------------- medium ----------------


@exercise(
    slug="longest-unique-run",
    difficulty="medium",
    topics=["String", "Sliding Window", "Hash Table"],
    title={"es": "Tramo más largo sin repetir", "en": "Longest run without repeats"},
    statement={
        "es": "Devuelve la longitud del tramo contiguo más largo de `s` en el que ningún carácter se repite.",
        "en": "Return the length of the longest contiguous stretch of `s` in which no character repeats.",
    },
    signature={"name": "longestUniqueRun", "params": [{"name": "s", "type": "string"}], "returns": "int"},
    follow_ups={"es": ["¿Y si se permiten como máximo k repetidos?"], "en": ["What if up to k repeats are allowed?"]},
    cases=[("abcabcbb",), ("bbbbb",), ("pwwkew",), ("",), ("dvdf",), ("abba",)],
    visible=3,
)
def longest_unique_run(s):
    last, start, best = {}, 0, 0
    for i, c in enumerate(s):
        if c in last and last[c] >= start:
            start = last[c] + 1
        last[c] = i
        best = max(best, i - start + 1)
    return best


@exercise(
    slug="merge-meetings",
    difficulty="medium",
    topics=["Array", "Sorting"],
    title={"es": "Unir reuniones", "en": "Merge meetings"},
    statement={
        "es": "Cada reunión es `[inicio, fin]`. Une las que se traslapan (o se tocan) y devuelve la lista resultante ordenada por inicio.",
        "en": "Each meeting is `[start, end]`. Merge the ones that overlap (or touch) and return the result sorted by start.",
    },
    signature={"name": "mergeMeetings", "params": [{"name": "meetings", "type": "int[][]"}], "returns": "int[][]"},
    follow_ups={"es": ["¿Cuántas salas necesitas como mínimo?"], "en": ["What's the minimum number of rooms needed?"]},
    cases=[([[1, 3], [2, 6], [8, 10], [15, 18]],), ([[1, 4], [4, 5]],), ([[5, 7], [1, 2]],), ([[1, 10], [2, 3], [4, 5]],), ([],)],
    visible=3,
)
def merge_meetings(meetings):
    out = []
    for s, e in sorted(meetings):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


@exercise(
    slug="group-anagrams",
    difficulty="medium",
    topics=["Array", "Hash Table", "String", "Sorting"],
    title={"es": "Agrupar anagramas", "en": "Group anagrams"},
    statement={
        "es": "Agrupa las palabras que son anagramas entre sí. Dentro de cada grupo, conserva el orden original; los grupos van en el orden en que aparece su primera palabra.",
        "en": "Group the words that are anagrams of each other. Keep the original order inside each group; groups go in the order their first word appears.",
    },
    signature={"name": "groupAnagrams", "params": [{"name": "words", "type": "string[]"}], "returns": "string[][]"},
    follow_ups={"es": ["¿Puedes evitar ordenar cada palabra?"], "en": ["Can you avoid sorting each word?"]},
    cases=[(["eat", "tea", "tan", "ate", "nat", "bat"],), ([""],), (["a"],), (["abc", "bca", "xyz", "zyx", "cab"],)],
    visible=2,
)
def group_anagrams(words):
    groups = {}
    for w in words:
        groups.setdefault("".join(sorted(w)), []).append(w)
    return list(groups.values())


@exercise(
    slug="top-k-frequent",
    difficulty="medium",
    topics=["Array", "Hash Table", "Heap (Priority Queue)", "Sorting"],
    title={"es": "Los k más frecuentes", "en": "Top k frequent"},
    statement={
        "es": "Devuelve los `k` números que más se repiten en `nums`, del más al menos frecuente. Si empatan, va primero el número menor.",
        "en": "Return the `k` numbers that appear most often in `nums`, from most to least frequent. On ties, the smaller number goes first.",
    },
    signature={"name": "topKFrequent", "params": [{"name": "nums", "type": "int[]"}, {"name": "k", "type": "int"}], "returns": "int[]"},
    follow_ups={"es": ["¿Se puede en O(n)?"], "en": ["Can it be done in O(n)?"]},
    cases=[([1, 1, 1, 2, 2, 3], 2), ([1], 1), ([4, 4, 5, 5, 6], 2), ([3, 0, 1, 0], 1), ([-1, -1, 2, 2, 3, 3, 3], 3)],
    visible=3,
)
def top_k_frequent(nums, k):
    count = {}
    for n in nums:
        count[n] = count.get(n, 0) + 1
    return [n for n, _ in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))[:k]]


@exercise(
    slug="count-islands",
    difficulty="medium",
    topics=["Array", "Depth-First Search", "Breadth-First Search", "Matrix"],
    title={"es": "Contar islas", "en": "Count islands"},
    statement={
        "es": "`grid` es un mapa con `1` (tierra) y `0` (agua). Una isla es un grupo de tierra conectado en horizontal o vertical. Devuelve cuántas islas hay.",
        "en": "`grid` is a map of `1` (land) and `0` (water). An island is land connected horizontally or vertically. Return how many islands there are.",
    },
    signature={"name": "countIslands", "params": [{"name": "grid", "type": "int[][]"}], "returns": "int"},
    follow_ups={"es": ["¿Y si el mapa no cabe en memoria?", "¿Cómo devolverías el tamaño de la isla más grande?"], "en": ["What if the map doesn't fit in memory?", "How would you return the size of the largest island?"]},
    cases=[([[1, 1, 0, 0], [1, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],), ([[1, 1, 1], [0, 1, 0], [1, 1, 1]],), ([[0]],), ([[1, 0, 1, 0, 1]],), ([],)],
    visible=3,
)
def count_islands(grid):
    seen = set()
    rows = len(grid)
    count = 0
    for r in range(rows):
        for c in range(len(grid[r])):
            if grid[r][c] == 1 and (r, c) not in seen:
                count += 1
                stack = [(r, c)]
                seen.add((r, c))
                while stack:
                    y, x = stack.pop()
                    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        ny, nx = y + dy, x + dx
                        if 0 <= ny < rows and 0 <= nx < len(grid[ny]) and grid[ny][nx] == 1 and (ny, nx) not in seen:
                            seen.add((ny, nx))
                            stack.append((ny, nx))
    return count


@exercise(
    slug="fewest-coins",
    difficulty="medium",
    topics=["Array", "Dynamic Programming"],
    title={"es": "Mínimo de monedas", "en": "Fewest coins"},
    statement={
        "es": "Con monedas de las denominaciones en `coins` (puedes repetir), devuelve el mínimo de monedas para sumar exactamente `amount`, o `-1` si no se puede.",
        "en": "Using coins of the denominations in `coins` (repeats allowed), return the fewest coins that add up to exactly `amount`, or `-1` if it can't be done.",
    },
    signature={"name": "fewestCoins", "params": [{"name": "coins", "type": "int[]"}, {"name": "amount", "type": "int"}], "returns": "int"},
    follow_ups={"es": ["¿Y si te piden cuántas combinaciones distintas hay?"], "en": ["What if you're asked how many distinct combinations exist?"]},
    cases=[([1, 2, 5], 11), ([2], 3), ([1], 0), ([3, 7], 20), ([186, 419, 83, 408], 6249)],
    visible=3,
)
def fewest_coins(coins, amount):
    inf = amount + 1
    best = [0] + [inf] * amount
    for a in range(1, amount + 1):
        for c in coins:
            if c <= a:
                best[a] = min(best[a], best[a - c] + 1)
    return best[amount] if best[amount] <= amount else -1


@exercise(
    slug="course-order",
    difficulty="medium",
    topics=["Graph", "Topological Sort", "Breadth-First Search"],
    title={"es": "Orden de cursos", "en": "Course order"},
    statement={
        "es": "Hay `n` cursos (de `0` a `n-1`). Cada par `[a, b]` en `prereqs` significa que para tomar `a` primero hay que tomar `b`. Devuelve `true` si se pueden terminar todos.",
        "en": "There are `n` courses (`0` to `n-1`). Each pair `[a, b]` in `prereqs` means you must take `b` before `a`. Return `true` if all courses can be finished.",
    },
    signature={"name": "canFinish", "params": [{"name": "n", "type": "int"}, {"name": "prereqs", "type": "int[][]"}], "returns": "bool"},
    follow_ups={"es": ["Devuelve un orden válido para tomarlos."], "en": ["Return a valid order to take them."]},
    cases=[(2, [[1, 0]]), (2, [[1, 0], [0, 1]]), (3, []), (4, [[1, 0], [2, 1], [3, 2], [1, 3]]), (5, [[1, 0], [2, 0], [3, 1], [3, 2], [4, 3]])],
    visible=3,
)
def can_finish(n, prereqs):
    indeg = [0] * n
    adj = [[] for _ in range(n)]
    for a, b in prereqs:
        adj[b].append(a)
        indeg[a] += 1
    queue = [i for i in range(n) if indeg[i] == 0]
    done = 0
    while queue:
        x = queue.pop()
        done += 1
        for y in adj[x]:
            indeg[y] -= 1
            if indeg[y] == 0:
                queue.append(y)
    return done == n


# ---------------- hard ----------------


@exercise(
    slug="trapped-rain",
    difficulty="hard",
    topics=["Array", "Two Pointers", "Stack", "Dynamic Programming"],
    title={"es": "Agua atrapada", "en": "Trapped rainwater"},
    statement={
        "es": "`heights` describe columnas de ancho 1. Después de llover, ¿cuántas unidades de agua quedan atrapadas entre ellas?",
        "en": "`heights` describes columns of width 1. After it rains, how many units of water are trapped between them?",
    },
    signature={"name": "trappedWater", "params": [{"name": "heights", "type": "int[]"}], "returns": "int"},
    follow_ups={"es": ["¿Puedes hacerlo con memoria O(1)?"], "en": ["Can you do it with O(1) extra memory?"]},
    cases=[([0, 1, 0, 2, 1, 0, 1, 3, 2, 1, 2, 1],), ([4, 2, 0, 3, 2, 5],), ([],), ([3, 0, 0, 2, 0, 4],), ([5, 4, 3, 2, 1],)],
    visible=3,
)
def trapped_water(heights):
    left, right = 0, len(heights) - 1
    lmax = rmax = water = 0
    while left < right:
        if heights[left] < heights[right]:
            lmax = max(lmax, heights[left])
            water += lmax - heights[left]
            left += 1
        else:
            rmax = max(rmax, heights[right])
            water += rmax - heights[right]
            right -= 1
    return water


@exercise(
    slug="median-two-sorted",
    difficulty="hard",
    topics=["Array", "Binary Search", "Divide and Conquer"],
    title={"es": "Mediana de dos listas ordenadas", "en": "Median of two sorted lists"},
    statement={
        "es": "Dadas dos listas ordenadas `a` y `b`, devuelve la mediana de todos sus elementos juntos. Apunta a O(log(m+n)).",
        "en": "Given two sorted lists `a` and `b`, return the median of all their elements combined. Aim for O(log(m+n)).",
    },
    signature={"name": "medianOfTwo", "params": [{"name": "a", "type": "int[]"}, {"name": "b", "type": "int[]"}], "returns": "double"},
    follow_ups={"es": ["¿Cómo generalizas a k listas?"], "en": ["How would you generalise to k lists?"]},
    cases=[([1, 3], [2]), ([1, 2], [3, 4]), ([], [1]), ([0, 0], [0, 0]), ([1, 5, 9], [2, 3, 4, 10])],
    visible=3,
)
def median_of_two(a, b):
    merged = sorted(a + b)
    n = len(merged)
    if n % 2:
        return float(merged[n // 2])
    return (merged[n // 2 - 1] + merged[n // 2]) / 2


def build():
    out = []
    for meta, fn in EX:
        cases = meta.pop("cases")
        visible = meta.pop("visible")
        tests = [{"args": copy.deepcopy(list(c)), "expected": fn(*copy.deepcopy(c)), "hidden": i >= visible} for i, c in enumerate(cases)]
        src = textwrap.dedent(inspect.getsource(fn))
        src = src[src.index("def "):]
        out.append({"kind": "coding", "compare": "exact", **meta, "tests": tests, "reference": {"python": src.strip() + "\n"},
                    "source": "cracker-original", "license": "proprietary"})
    path = Path(__file__).resolve().parents[1] / "app" / "exercises" / "coding.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {len(out)} exercises to {path}")


if __name__ == "__main__":
    build()
