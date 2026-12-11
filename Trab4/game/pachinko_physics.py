from collections.abc import Sequence

import pygame


Vector = pygame.Vector2
Point = Vector | tuple[float, float]


def circle_polygon_contact(
    center: Point,
    radius: float,
    polygon: Sequence[Point],
) -> tuple[Vector, float] | None:
    """Return the separating normal and penetration for a circle and convex polygon."""
    if radius <= 0:
        raise ValueError("radius must be positive")

    vertices = [Vector(point) for point in polygon]
    if len(vertices) < 3:
        raise ValueError("polygon must have at least three points")

    circle_center = Vector(center)
    axes: list[Vector] = []

    for index, vertex in enumerate(vertices):
        edge = vertices[(index + 1) % len(vertices)] - vertex
        if edge.length_squared() > 0:
            axes.append(Vector(-edge.y, edge.x).normalize())

    closest_vertex = min(
        vertices,
        key=lambda vertex: (vertex - circle_center).length_squared(),
    )
    vertex_axis = closest_vertex - circle_center
    if vertex_axis.length_squared() > 0:
        axes.append(vertex_axis.normalize())

    smallest_depth = float("inf")
    collision_normal: Vector | None = None

    for axis in axes:
        projections = [vertex.dot(axis) for vertex in vertices]
        polygon_min = min(projections)
        polygon_max = max(projections)
        circle_projection = circle_center.dot(axis)
        circle_min = circle_projection - radius
        circle_max = circle_projection + radius

        move_positive = polygon_max - circle_min
        move_negative = circle_max - polygon_min
        if move_positive < 0 or move_negative < 0:
            return None

        if move_positive < move_negative:
            depth = move_positive
            normal = axis
        else:
            depth = move_negative
            normal = -axis

        if depth < smallest_depth:
            smallest_depth = depth
            collision_normal = normal

    if collision_normal is None:
        return None

    return collision_normal, smallest_depth


def circle_circle_contact(
    center_a: Point,
    center_b: Point,
    radius: float,
) -> tuple[Vector, float] | None:
    if radius <= 0:
        raise ValueError("radius must be positive")

    difference = Vector(center_b) - Vector(center_a)
    diameter = radius * 2
    distance_squared = difference.length_squared()
    if distance_squared >= diameter * diameter:
        return None

    if distance_squared == 0:
        return Vector(1, 0), diameter

    distance = distance_squared**0.5
    return difference / distance, diameter - distance


def reflect_velocity(
    velocity: Point,
    normal: Point,
    restitution: float,
) -> Vector:
    if not 0 <= restitution <= 1:
        raise ValueError("restitution must be between 0 and 1")

    result = Vector(velocity)
    surface_normal = Vector(normal)
    if surface_normal.length_squared() == 0:
        raise ValueError("normal must not be zero")

    surface_normal.normalize_ip()
    normal_speed = result.dot(surface_normal)
    if normal_speed < 0:
        result -= (1 + restitution) * normal_speed * surface_normal

    return result


