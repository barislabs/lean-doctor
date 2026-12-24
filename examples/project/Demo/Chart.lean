/- Synthetic source locations for the workspace example. -/
namespace Demo

def samplePoint : Nat := 1
def origin : Nat := 0

-- The comparison log also includes an unrelated warning.
-- This fixture is for static checks only.

section

example : String := by
  -- Examine the expected and actual types.
  exact
        samplePoint

example : String := by
  -- The opening message is the same.
  -- The expression is different.
  exact
        origin

end
end Demo
