@model_validator(mode="after")
def _check_ranges(self) -> Self:
    if self.logical_max <= self.logical_min:
        raise ValueError("logical_max must be greater than logical_min")
    for name, values in (("rest", self.rest), ("sweep", self.sweep)):
        for index, value in enumerate(values):
            if not self.logical_min <= value <= self.logical_max:
                raise ValueError(
                    f"{name}[{index}]={value} is outside "
                    f"[{self.logical_min}, {self.logical_max}]"
                )
    if self.self_centering and not self.rest:
        raise ValueError("self-centering axes need rest samples to assess the center")
    return self
