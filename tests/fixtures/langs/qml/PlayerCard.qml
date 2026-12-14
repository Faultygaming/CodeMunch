import QtQuick 2.15
import QtQuick.Controls as Controls
import "widgets" as Widgets

// Card that shows one player's score.
Rectangle {
    id: card
    property int score: 0
    property alias title: heading.text
    signal picked(int index)

    enum Layout { Compact, Wide }

    /** Adds points and clamps at zero. */
    function addPoints(n) {
        score = Math.max(0, score + n)
    }

    Column {
        Text {
            id: heading
            text: "Player"
        }
        Widgets.Meter { id: meter; value: card.score }
    }

    Behavior on opacity {
        NumberAnimation { id: fade; duration: 120 }
    }

    background: Rectangle {
        id: backdrop
        function tint() { return "#202020" }
    }

    states: [
        State { id: chosen; name: "chosen" }
    ]

    component Badge: Controls.Label {
        property string caption
        text: caption
    }

    MouseArea {
        anchors.fill: parent
        onClicked: card.picked(0)
    }
}
