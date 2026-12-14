---
name: Raksha
description: Saffron accents and warm surfaces for rural care coordination.
colors:
  saffron: "#f5a43a"
  honey: "#ffc16a"
  cream: "#fff8ec"
  linen: "#f7ead6"
  ink: "#2d2119"
  espresso: "#351b10"
  white: "#ffffff"
  shield: "#0f3d33"
  pulse: "#4ade80"
typography:
  display:
    fontFamily: "Bricolage Grotesque, IBM Plex Sans, sans-serif"
  editorial:
    fontFamily: "Instrument Serif, Georgia, serif"
  body:
    fontFamily: "IBM Plex Sans, system-ui, sans-serif"
  mono:
    fontFamily: "IBM Plex Mono, ui-monospace, monospace"
rounded:
  control: "8px"
  card: "12px"
  dashboard: "20px"
spacing:
  sm: "8px"
  md: "16px"
  lg: "24px"
components:
  button-primary:
    backgroundColor: "{colors.saffron}"
    textColor: "{colors.espresso}"
    rounded: "{rounded.control}"
    height: "44px"
    padding: "10px 16px"
  card:
    backgroundColor: "{colors.white}"
    rounded: "{rounded.card}"
---

# Design System: Raksha

## Overview

The public site pairs rural care illustrations with editorial headlines. The workspace uses cream around white work surfaces, dark text, and role-specific dashboard illustrations.

## Colors

- **Saffron** marks primary actions. Honey is its hover state.
- **Cream and linen** support cards and section boundaries. Ink and espresso carry foreground text.
- **Shield green and bright heartbeat green** are the original logo colors.
- **Status colors** pair a written label with green for low risk, amber for medium, orange for high, and rose for critical. Lampang research estimates use violet and clinician review uses amber.

## Typography

Bricolage Grotesque handles headings and dashboard numbers. Instrument Serif appears in landing headlines and the patient greeting. IBM Plex Sans carries forms and reading text. IBM Plex Mono distinguishes record IDs and operational metadata.

## Layout

Dashboard banners place the illustration beside the heading and stack it below the copy on narrow screens. The desktop sidebar becomes a mobile menu. Shared cards use 16px content padding on small screens and 20px from the small breakpoint.

## Elevation & Depth

White cards use a subtle warm shadow and border. A stronger shadow supports floating surfaces. Saffron primary actions use an inset edge.

## Shapes

Controls use an 8px radius, cards use 12px, and dashboard banners use 20px. Status chips use fully rounded ends.

## Components

- **Buttons** share size and loading behavior across primary, secondary, ghost, danger, warning, and dark variants.
- **Fields** pair a visible label with a bordered white input and a focus ring.
- **Navigation** uses a pale saffron active background and a darker leading border.
- **Assessment** gives workflow risk and the model decision separate labeled regions.

## Do's and Don'ts

- **Do** preserve the original green mark alongside the saffron theme.
- **Do** keep status meaning available in text and preserve visible keyboard focus.
