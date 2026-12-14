// The ONVIF parent owns the pipes. Never put the camera URL in argv or logs.
package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"time"

	"github.com/AlexxIT/go2rtc/pkg/wyze"
)

type motor interface {
	GetPTZPosition() (byte, uint16, error)
	SetPTZPosition(byte, uint16) error
	RotateByAction(byte, byte) error
	ResetRotation() error
}
type command struct {
	Action     string
	Horizontal *int
	Vertical   *int
}
type position struct {
	Horizontal uint16 `json:"horizontal"`
	Vertical   byte   `json:"vertical"`
}

func execute(c motor, cmd command) (any, error) {
	var err error
	switch cmd.Action {
	case "position":
		v, h, e := c.GetPTZPosition()
		if e != nil || v > 180 || h > 359 {
			return nil, fmt.Errorf("position unavailable")
		}
		return position{h, v}, nil
	case "goto":
		if cmd.Vertical == nil || cmd.Horizontal == nil || *cmd.Vertical < 0 || *cmd.Vertical > 180 || *cmd.Horizontal < 0 || *cmd.Horizontal > 359 {
			return nil, fmt.Errorf("invalid target")
		}
		err = c.SetPTZPosition(byte(*cmd.Vertical), uint16(*cmd.Horizontal))
	case "stop":
		err = c.RotateByAction(0, 5)
	case "home":
		err = c.ResetRotation()
	default:
		return nil, fmt.Errorf("invalid action")
	}
	return true, err
}
func main() {
	in := bufio.NewScanner(os.Stdin)
	if !in.Scan() {
		return
	}
	c, err := wyze.Dial(in.Text())
	if err != nil {
		return
	}
	defer c.Close()
	out := json.NewEncoder(os.Stdout)
	for {
		idle := time.AfterFunc(120*time.Second, func() { os.Exit(0) })
		if !in.Scan() || !idle.Stop() {
			return
		}
		var cmd command
		if json.Unmarshal(in.Bytes(), &cmd) != nil {
			return
		}
		reply, err := execute(c, cmd)
		if err != nil || out.Encode(reply) != nil {
			return
		}
	}
}
