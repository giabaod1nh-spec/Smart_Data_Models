"""Local cooperation at the unsignalised merge south-east of D.

Only request adjacent lane changes and temporary deceleration. SUMO retains
its normal lane-change, right-of-way, car-following and collision checks.
"""
ROAD = "35114207#4"
RIGHT = ROAD + "_0"
RETURN = "694942823_0"
EXIT = "-694942823"
BEND = ":411924053_0_0"
UTURN = ":411924053_10_0"


def heads_for_exit(v, car):
    route = v.getRoute(car)
    i = v.getRouteIndex(car)
    return 0 <= i < len(route) - 1 and route[i + 1] == EXIT


class MergeAssist:
    def __init__(self):
        self.next_check = 0
        self.rest_until = 0
        self.release = {}
        self.changed = {}
        self.failed = False

    def tick(self, t, now, suspended=False):
        if now < self.next_check:
            return
        self.next_check = now + .5
        v = t.vehicle
        if self.release:
            live = set(v.getIDList())
            for car, until in list(self.release.items()):
                if car not in live or suspended or now >= until:
                    if car in live:
                        v.setSpeed(car, -1)
                    del self.release[car]
        if suspended or self.failed:
            return
        if not hasattr(self, "length"):
            lanes = set(t.lane.getIDList())
            if not {RIGHT, ROAD + "_1", ROAD + "_2", RETURN, EXIT + "_0", BEND, UTURN} <= lanes:
                self.failed = True
                return
            self.length = t.lane.getLength(RIGHT)
            self.return_length = t.lane.getLength(RETURN)
        self.changed = {car: end for car, end in self.changed.items() if end > now}
        ids = t.lane.getLastStepVehicleIDs
        lanes = [ids(f"{ROAD}_{i}") for i in range(3)]
        self._yield_turn(t, now, lanes[0])
        if not self.release:
            self._merge(t, now, lanes)

    def _yield_turn(self, t, now, right):
        if not right or now < self.rest_until:
            return
        ids, v = t.lane.getLastStepVehicleIDs, t.vehicle
        turning = ids(UTURN)
        if not turning:
            incoming = ids(RETURN)
            if not incoming:
                return
            head = incoming[-1]
            if (self.return_length - v.getLanePosition(head) > 8
                    or v.getSpeed(head) >= .5 or v.getAccumulatedWaitingTime(head) < 8 or not heads_for_exit(v, head)):
                return
            turning = [head]
        elif not any(v.getAccumulatedWaitingTime(car) >= 3 and v.getSpeed(car) < .5 for car in turning):
            return

        # Reserve space for vehicles already committed, including long vehicles.
        outgoing = ids(EXIT + "_0")
        if outgoing:
            free = v.getLanePosition(outgoing[0]) - v.getLength(outgoing[0])
            need = sum(v.getLength(car) + v.getMinGap(car) for car in (*ids(BEND), *turning))
            if free < need + 2:
                return
        # Pause only approaching right-turners, never vehicles inside the junction.
        for car in reversed(right[-5:]):
            distance = self.length - v.getLanePosition(car)
            if distance > 36:
                break
            speed = v.getSpeed(car)
            if speed > 6 or distance < speed * speed / 4 + .5:
                continue
            if heads_for_exit(v, car):
                v.slowDown(car, 0., max(1., speed / 2))
                self.release[car] = now + 3
                self.rest_until = now + 15

    def _merge(self, t, now, lanes):
        v = t.vehicle
        # Bound calls on crowded approaches. Give returning traffic first choice.
        for i in (2, 1, 0):
            queue = lanes[i]
            if not queue:
                continue
            candidates = list(reversed(queue[-2:]))
            if len(queue) >= 4:
                candidates += [queue[len(queue) // 2], queue[0]]
            for car in candidates:
                if car in self.changed or v.getWaitingTime(car) < 3:
                    continue
                remaining = self.length - v.getLanePosition(car)
                if remaining < 4 or not heads_for_exit(v, car):
                    continue
                # Keep at least 45 m per return lane plus a stopping margin.
                if i and remaining < 45 * i + 25:
                    direction = -1
                elif (i < 2 and remaining > 45 * (i + 1) + 35
                      and len(lanes[i + 1]) + 2 < len(queue)):
                    direction = 1
                else:
                    continue
                target = f"{ROAD}_{i + direction}"
                kind = v.getVehicleClass(car)
                allowed = t.lane.getAllowed(target)
                if (allowed and kind not in allowed) or kind in t.lane.getDisallowed(target):
                    continue
                side = int(direction < 0)
                leaders = v.getNeighbors(car, side + 2)
                followers = v.getNeighbors(car, side)
                if any(gap < 2 for _, gap in leaders):
                    continue
                tight = [(other, gap) for other, gap in followers
                         if gap < max(2., v.getSpeed(other) * 1.5)]
                if tight:
                    if direction < 0 and v.getWaitingTime(car) >= 5:
                        other, gap = min(tight, key=lambda pair: pair[1])
                        speed = v.getSpeed(other)
                        if gap >= 0 and .5 < speed <= 5 and other not in self.changed:
                            v.slowDown(other, speed * .5, 1.5)
                            self.release[other] = now + 2
                            self.changed[other] = now + 6
                            return
                    continue
                # Sublane neighbours may only cover part of the target lane.
                # Require clearance across its full width before requesting a move.
                pos = v.getLanePosition(car)
                back = pos - v.getLength(car)
                if any(back - max(5., v.getSpeed(other) * 2) < v.getLanePosition(other)
                       < pos + v.getLength(other) + 4 for other in lanes[i + direction]):
                    continue
                if not v.couldChangeLane(car, direction):
                    continue
                v.changeLane(car, i + direction, 2.)
                self.changed[car] = now + 5
                return
