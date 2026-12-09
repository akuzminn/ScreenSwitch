## Українською

Експериментальний режим «Мінімальна затримка» читає кадри за довжиною з локального потоку FFmpeg, щоб не чекати наступного кадру. Зменшено запас часу на відтворення. Решта профілів не змінена. Це не усуває затримку мережі або декодування на Apple TV.

## English

Adds an experimental Minimum Delay preset that reads completed frames directly from the local FFmpeg stream and uses a shorter playout lead. Previous presets remain available. End-to-end delay still depends on the network and Apple TV.