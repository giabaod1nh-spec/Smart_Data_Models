package com.traffic.server.analytics.serving.direct;

import java.util.*;

public record GoldSelectionFingerprint(String value) {
    public static GoldSelectionFingerprint of(Object snapshot) {
        return new GoldSelectionFingerprint(GoldCanonical.hash(snapshot));
    }
}
