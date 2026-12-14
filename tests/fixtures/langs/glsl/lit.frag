#version 450

layout(location = 0) in vec3 vNormal;
layout(location = 1) in vec2 vUv;
layout(location = 0) out vec4 outColor;

uniform sampler2D uAlbedo;

layout(std140, binding = 0) uniform Lighting {
    vec3 lightDir;
    float ambient;
} lighting;

const float GAMMA = 2.2;

struct Material {
    vec3 tint;
    float rough;
};

// Lambert term, clamped to zero.
float lambert(vec3 n, vec3 l);

float lambert(vec3 n, vec3 l)
{
    return max(dot(n, l), 0.0);
}

vec3 toSrgb(vec3 c) { return pow(c, vec3(1.0 / GAMMA)); }

void main()
{
    float d = lambert(normalize(vNormal), lighting.lightDir);
    outColor = vec4(toSrgb(texture(uAlbedo, vUv).rgb * (d + lighting.ambient)), 1.0);
}
