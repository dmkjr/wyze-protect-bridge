package main

import "testing"

type fakeMotor struct {
	position
	stop, home bool
}

func (f *fakeMotor) GetPTZPosition() (byte, uint16, error) { return f.Vertical, f.Horizontal, nil }
func (f *fakeMotor) SetPTZPosition(v byte, h uint16) error { f.position = position{h, v}; return nil }
func (f *fakeMotor) RotateByAction(d, s byte) error        { f.stop = d == 0; return nil }
func (f *fakeMotor) ResetRotation() error                  { f.home = true; return nil }
func TestPosition(t *testing.T) {
	f := &fakeMotor{}
	h, v := 355, 84
	if _, err := execute(f, command{"goto", &h, &v}); err != nil {
		t.Fatal(err)
	}
	if got, err := execute(f, command{Action: "position"}); err != nil || got != (position{355, 84}) {
		t.Fatal(got, err)
	}
	for _, a := range []string{"stop", "home"} {
		if _, err := execute(f, command{Action: a}); err != nil {
			t.Fatal(err)
		}
	}
	if !f.stop || !f.home {
		t.Fatal("missing command")
	}
}
func TestBounds(t *testing.T) {
	f := &fakeMotor{}
	h, v := 360, -1
	for _, cmd := range []command{{"goto", &h, &v}, {Action: "goto"}, {Action: "other"}} {
		if _, err := execute(f, cmd); err == nil {
			t.Fatal("accepted invalid command")
		}
	}
}
