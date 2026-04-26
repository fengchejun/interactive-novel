from typing import Dict, List, Tuple


class LocationSystem:
    def __init__(self) -> None:
        self.graph: Dict[str, List[Tuple[str, int]]] = {
            "start_village": [("town_square", 1), ("forest_edge", 2)],
            "town_square": [("start_village", 1), ("guild_hall", 1), ("market", 1)],
            "forest_edge": [("start_village", 2), ("old_ruins", 3)],
            "guild_hall": [("town_square", 1)],
            "market": [("town_square", 1)],
            "old_ruins": [("forest_edge", 3)],
        }

    def can_move(self, current_location: str, target_location: str) -> bool:
        neighbors = [loc for loc, _ in self.graph.get(current_location, [])]
        return target_location in neighbors

    def move_cost(self, current_location: str, target_location: str) -> int:
        for loc, cost in self.graph.get(current_location, []):
            if loc == target_location:
                return cost
        return 0

    def fallback_location(self, current_location: str) -> str:
        neighbors = self.graph.get(current_location, [])
        return neighbors[0][0] if neighbors else current_location
