from typing import Dict, List, Tuple


class LocationSystem:
    def __init__(self) -> None:
        # 基于欢迎来到实力至上主义的教室世界观构建的地点连通图
        self.graph: Dict[str, List[Tuple[str, int]]] = {
            # 教学楼区域
            "classroom_1d": [("admin_office", 1), ("library", 1), ("sports_field", 2)],
            "admin_office": [("classroom_1d", 1), ("faculty_dorm", 1)],
            "library": [("classroom_1d", 1), ("keyaki_mall", 2)],
            "sports_field": [("classroom_1d", 2), ("campus_edge", 3)],
            "campus_edge": [("sports_field", 3)],
            
            # 商业区
            "keyaki_mall": [("library", 2), ("town_square", 1)],
            "town_square": [("keyaki_mall", 1), ("market", 1), ("student_dorm", 2)],
            "market": [("town_square", 1)],
            
            # 住宿区
            "student_dorm": [("town_square", 2), ("classroom_1d", 2)],
            "faculty_dorm": [("admin_office", 1)],
            "dorm_student": [("town_square", 2)],
            "dorm_staff": [("admin_office", 1)],
            "village_house": [("town_square", 1)],
            
            # 兼容旧地点
            "start_village": [("town_square", 1)],
            "guild_hall": [("town_square", 1)],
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
